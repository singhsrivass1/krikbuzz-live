"""AI writes constrained commentary templates and selects grounded answer and highlight IDs."""
import asyncio
import json
import logging
import re
import time

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, ConfigDict

from . import questions
from .cricket import scoreboard
from .stats import read_story

REFUSAL = "I can't answer that from the stored match data."
NOT_UNDERSTOOD = ("I couldn't work out that question just now. Try a shorter one, such as "
                  "\"Who is the top scorer?\" or \"What was the last wicket?\"")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=300)


def outcome(e):
    if e["wicket"]:
        return "wicket"
    if e["extra"] == "wide":
        return "wide"
    if e["extra"] == "no_ball":
        return f'no-ball with {e["bat_runs"]} off the bat'
    return {0:"dot ball", 1:"single", 2:"two runs", 3:"three runs", 4:"four", 6:"six"}[e["bat_runs"]]


def leader(s):
    high = max(b["runs"] for b in s["batters"].values())
    if not high:
        return None
    names = ", ".join(n for n,b in s["batters"].items() if b["runs"] == high)
    return f"{names} ({high} run{'s' if high != 1 else ''})"


def highlights(s):
    facts = [f'{s["batting_team"]} finished on {s["runs"]}/{s["wickets"]}.',
             f'The innings lasted {s["overs"]} overs.',
             f'The run rate was {s["run_rate"]}.']
    if leader(s):
        facts.append("Top scoring: " + leader(s) + ".")
    if s["target"] is not None:
        delta = s["runs"] - s["first_innings"]
        facts.append("The chase succeeded." if delta > 0 else
                     "The scores were level." if delta == 0 else f'The bowling side won by {-delta} runs.')
    return facts


def fallback(event):
    result = {"commentary": f'{event["bowler"]} to {event["batter"]} — {outcome(event)}.',
              "commentary_source": "fallback"}
    s = event["scoreboard"]
    if s["complete"]:
        facts = highlights(s)
        result.update(summary=[facts[0], facts[-1], facts[1]], summary_source="fallback")
    return result


def snapshot(db, match):
    with db.transaction() as conn:
        row = conn.execute("SELECT seq,state FROM matches WHERE id=?", (match,)).fetchone()
        if row is None:
            raise HTTPException(404, "Match not found")
        return row["seq"], scoreboard(json.loads(row["state"]))


def options(question, s):
    q = " ".join(question.casefold().replace("’","'").split()).rstrip("?.!")
    q = re.sub(r"^(?:what is|what's|who is|who's|show me|tell me) (?:the )?", "", q)
    q = re.sub(r" (?:right now|so far|in this innings|currently)$", "", q)
    if q in ("top scorer","top run scorer","highest scorer","leading scorer","leading run scorer",
             "who scored the most runs","who has the most runs","who has scored the most runs"):
        top = leader(s)
        return [f"Current innings leader: {top}.", f"Most runs this innings: {top}."] if top else []
    if q in ("score","current score","live score","match score","score now","how many runs","how many runs have been scored"):
        score = f'{s["runs"]}/{s["wickets"]}'
        return [f'{s["batting_team"]}: {score} after {s["overs"]} overs.', f'{score} in {s["overs"]} overs for {s["batting_team"]}.']
    if q in ("run rate","current run rate","run rate now","crr") and s["legal_balls"]:
        return [f'Run rate: {s["run_rate"]}.', f'{s["run_rate"]} runs per over.']
    if q in ("how many wickets","wickets","how many wickets have fallen","wickets lost"):
        return [f'Wickets lost: {s["wickets"]}.', f'{s["wickets"]} wickets down.']
    if q in ("overs","how many overs","how many overs have been bowled"):
        return [f'Overs: {s["overs"]}.', f'{s["legal_balls"]} legal deliveries ({s["overs"]} overs).']
    if s["target"] is not None:
        if q in ("target","chase target"):
            return [f'Target: {s["target"]}.', f'Winning score: {s["target"]}.']
        if q in ("how many runs are needed","runs needed","how many runs to win") and not s["complete"]:
            need = s["target"] - s["runs"]
            return [f'{need} runs needed.', f'The batting side needs {need} more.']
    return []


def persist(db, event, data):
    with db.transaction(write=True) as c:
        c.execute("""INSERT INTO insights(match_id,seq,payload) VALUES (?,?,?)
                     ON CONFLICT(match_id,seq) DO UPDATE SET payload=excluded.payload""",
                  (event["matchId"],event["seq"],json.dumps(data)))


def history(db, match, since, limit):
    with db.transaction() as c:
        if not c.execute("SELECT id FROM matches WHERE id=?", (match,)).fetchone():
            raise HTTPException(404, "Match not found")
        rows = c.execute("""SELECT b.seq,b.payload,i.payload AS enriched FROM balls b
            LEFT JOIN insights i ON i.match_id=b.match_id AND i.seq=b.seq
            WHERE b.match_id=? AND b.seq>? ORDER BY b.seq LIMIT ?""",(match,since,limit)).fetchall()
        return {"insights":[{"ball_seq":r["seq"], **(json.loads(r["enriched"]) if r["enriched"]
                             else fallback(json.loads(r["payload"])))} for r in rows]}


class Insights:
    def __init__(self, db, settings, client, publish):
        self.db, self.settings, self.client, self.publish = db, settings, client, publish
        self.queue = asyncio.Queue(32)
        self.cache = {}
        self.next_template = {}
        self.next_summary = {}
        self.summary_order = {}
        self.retry_after = 0
        self.slots = asyncio.Semaphore(4)

    async def request(self, instruction, facts):
        if not self.settings.groq_key or time.monotonic() < self.retry_after or self.slots.locked():
            return None
        try:
            async with self.slots, asyncio.timeout(3):
                r = await self.client.post("https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization":"Bearer "+self.settings.groq_key},
                    json={"model":self.settings.insight_model,
                          **({"reasoning_effort":"low","include_reasoning":False} if self.settings.insight_model.startswith("openai/gpt-oss-") else {}),
                          "max_completion_tokens":768, "response_format":{"type":"json_object"},
                          "messages":[{"role":"system","content":"Act as a cricket editor. " + instruction},
                                      {"role":"user","content":json.dumps(facts)}]})
                if r.is_error:
                    logging.warning("Groq insights HTTP %s", r.status_code)
                if r.status_code == 429:
                    self.retry_after = time.monotonic()+60
                r.raise_for_status()
                choice = r.json()["choices"][0]
                if choice["finish_reason"] != "stop":
                    return None
                return json.loads(choice["message"]["content"])
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, IndexError):
            pass
        return None

    async def choose(self, kind, facts, count=1):
        instruction = (f"{kind}. Return JSON with only the key picks containing {count} unique "
                       "zero-based integer indices from choices, in editorial order. Never add prose.")
        data = await self.request(instruction, facts)
        if not isinstance(data, dict) or set(data) != {"picks"}:
            return None
        picks = data["picks"]
        if (isinstance(picks, list) and len(picks) == count
                and all(type(n) is int and 0 <= n < len(facts["choices"]) for n in picks)
                and len(set(picks)) == count):
            return picks
        return None

    async def write_lines(self, key):
        instruction = """Write three distinct short cricket commentary templates for this outcome.
Return JSON {"lines":[...]} with three strings. In EACH use the literal placeholders {bowler},
{batter} and {result} exactly once. No real names or stats. Combine one of these clauses:
{bowler} to {batter} | {batter} faces {bowler} | {bowler} bowls to {batter} |
{batter} against {bowler} | {bowler} delivers to {batter}
with {result} before or after it. Use punctuation between the two parts. No other words.
Example: "{result}! {batter} faces {bowler}." """
        data = await self.request(instruction, {"outcome":key})
        if not isinstance(data,dict) or set(data) != {"lines"} or not isinstance(data["lines"], list):
            return None
        lines = data["lines"]
        if len(lines) != 3:
            return None
        clause = r"(?:[{]bowler[}] (?:to|bowls to|delivers to) [{]batter[}]|[{]batter[}] (?:faces|against) [{]bowler[}])"
        sep = r" *[.!,:—–-] *"
        result = r"[{]result[}]"
        grammar = f"(?:{clause}{sep}{result}|{result}{sep}{clause})[.!]?"
        if all(isinstance(line,str) and len(line)<=100 and re.fullmatch(grammar,line) for line in lines):
            return lines
        return None

    async def ask(self, match, question):
        seq, s = await asyncio.to_thread(snapshot,self.db,match)
        lines = options(question,s)
        if not lines:
            return await self.look_up(match, question)
        picks = await self.choose("Choose the clearest answer", {"question":question,"choices":lines})
        return {"answer":lines[picks[0] if picks else 0],"seq":seq,"source":"groq" if picks else "fallback"}

    async def look_up(self, match, question):
        """All other questions: find the statistics that answer it, then let code write the answer."""
        story = await asyncio.to_thread(read_story,self.db,match)
        lookups, source = questions.match_simple(question,story), "fallback"
        if lookups is None:
            picked = await self.request(questions.PICK, {"lookups":questions.catalogue(),
                                                         "players":story.players(),"question":question})
            if not isinstance(picked,dict):  # no AI right now: say so, instead of blaming the match data
                return {"answer":NOT_UNDERSTOOD,"seq":story.seq,"source":"refusal"}
            lookups, source = picked.get("lookups"), "groq"
        answer = questions.answer(lookups,story)
        return {"answer":answer or REFUSAL,"seq":story.seq,"source":source if answer else "refusal"}

    def enqueue(self, event):
        if self.settings.groq_key and not self.queue.full():
            self.queue.put_nowait(event)

    async def enrich(self, event):
        result = fallback(event)
        key = outcome(event)
        if key not in self.cache and time.monotonic() >= self.next_template.get(key, 0):
            # Permit one immediate recovery after a timeout, then back off per outcome.
            self.next_template[key] = time.monotonic() + (21600 if key in self.next_template else 0)
            lines = await self.write_lines(key)
            if lines:
                self.cache[key] = lines
        if key in self.cache:
            template = self.cache[key][event["seq"] % 3]
            result.update(commentary=template.format(result=key.capitalize() if template.startswith("{result}") else key,
                                                     bowler=event["bowler"], batter=event["batter"]),
                          commentary_source="groq_template")
        if event["scoreboard"]["complete"]:
            choices = highlights(event["scoreboard"])
            shape = (event["innings"], len(choices))
            picks = None
            if time.monotonic() >= self.next_summary.get(shape, 0):
                picks = await self.choose("Choose three innings highlights including the final score at index zero",
                                          {"choices":choices},3)
                if self.settings.production:
                    self.next_summary[shape] = time.monotonic() + (7200 if picks and 0 in picks else 120)
            if picks and 0 in picks:
                self.summary_order[shape] = picks
                result.update(summary=[choices[i] for i in picks],summary_source="groq_selection")
            elif shape in self.summary_order and self.settings.production:
                result.update(summary=[choices[i] for i in self.summary_order[shape]],summary_source="cached_order")
        return result

    async def run(self):
        while True:
            event = await self.queue.get()
            try:
                result = await self.enrich(event)
                if result != fallback(event):
                    await asyncio.to_thread(persist,self.db,event,result)
                    self.publish(dict(type="insight",matchId=event["matchId"],ball_seq=event["seq"],**result))
            except Exception:
                logging.exception("Insight worker failed for seq %s",event["seq"])
            finally:
                self.queue.task_done()


def recent_summaries(db, match):
    """Bounded scan of recent innings, independent of the client's 60-ball feed."""
    with db.transaction() as c:
        if not c.execute("SELECT seq FROM matches WHERE id=?", (match,)).fetchone():
            raise HTTPException(404, "Match not found")
        rows = c.execute("""SELECT b.payload, i.payload AS enriched FROM balls b
            LEFT JOIN insights i ON i.match_id=b.match_id AND i.seq=b.seq
            WHERE b.match_id=? AND b.seq>(SELECT seq-1200 FROM matches WHERE id=?) AND b.payload LIKE ?
            ORDER BY b.seq DESC LIMIT 6""", (match, match, '%"summary":%')).fetchall()
    items = []
    for row in rows:
        event = json.loads(row["payload"])
        data = json.loads(row["enriched"]) if row["enriched"] else event
        if data.get("summary"):
            items.append(dict(ball_seq=event["seq"], innings=event["innings"], cycle=event["cycle"],
                              summary=data["summary"], summary_source=data["summary_source"]))
    return {"summaries": items}
