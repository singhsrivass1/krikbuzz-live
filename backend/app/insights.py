"""The connection to the AI, "Ask the match", and the innings highlights.

In this file the AI only makes choices: which statistics answer a question, and which three facts
sum up an innings. Code works out every sentence from the stored balls.
"""
import asyncio
import json
import logging
import time

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import questions
from .stats import summary_of

REFUSAL = "I can't answer that from the stored match data."
NOT_UNDERSTOOD = ("I couldn't work out that question just now. Try a shorter one, such as "
                  "\"Who is the top scorer?\" or \"What was the last wicket?\"")
HIGHLIGHTS = """These sentences sum up one innings of a cricket match. Pick the three that a fan who missed it would
most want to read: always number 0, the score, and two more. Return JSON only: {"picks": [0, 2, 5]}"""


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=300)


class Insights:
    def __init__(self, db, settings, client, stories, publish):
        self.db, self.settings, self.client, self.stories, self.publish = db, settings, client, stories, publish
        self.retry_after = 0
        self.slots = asyncio.Semaphore(4)
        self.understood = {}   # question -> the statistics that answer it, so a popular question costs one AI call
        self.innings = asyncio.Queue(32)
        self.order = {}        # kind of innings -> the highlights the AI picked last
        self.next_order = {}

    async def request(self, instruction, facts, seconds=3, **options):
        """One AI call. Returns the JSON object it answered with, or None: every feature has a plan B."""
        if not self.settings.groq_key or time.monotonic() < self.retry_after or self.slots.locked():
            return None
        try:
            async with self.slots, asyncio.timeout(seconds):
                r = await self.client.post("https://api.groq.com/openai/v1/chat/completions", timeout=seconds,
                    headers={"Authorization": "Bearer " + self.settings.groq_key},
                    json={"model": self.settings.insight_model,
                          **({"reasoning_effort": "low", "include_reasoning": False}
                             if self.settings.insight_model.startswith("openai/gpt-oss-") else {}),
                          "max_completion_tokens": 768, "response_format": {"type": "json_object"}, **options,
                          "messages": [{"role": "system", "content": "Act as a cricket editor. " + instruction},
                                       {"role": "user", "content": json.dumps(facts)}]})
                if r.is_error:
                    logging.warning("Groq insights HTTP %s", r.status_code)
                if r.status_code == 429:
                    self.retry_after = time.monotonic() + 60
                r.raise_for_status()
                choice = r.json()["choices"][0]
                if choice["finish_reason"] == "stop":
                    answer = json.loads(choice["message"]["content"])
                    return answer if isinstance(answer, dict) else None
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, IndexError):
            pass
        return None

    # ---- Ask the match ----

    async def ask(self, match, question):
        story = await self.stories.get(match)
        lookups, source = questions.match_simple(question, story), "rules"
        if lookups is None:
            lookups, source = await self.understand(question, story), "groq"
        if lookups is None:  # no AI right now: say so, instead of blaming the match data
            return {"answer": NOT_UNDERSTOOD, "seq": story.seq, "source": "refusal"}
        answer = questions.answer(lookups, story)
        return {"answer": answer or REFUSAL, "seq": story.seq, "source": source if answer else "refusal",
                "lookups": [choice["name"] for choice in lookups]}

    async def understand(self, question, story):
        """The AI picks the statistics that answer a question. It sees the question, but never the score."""
        key = " ".join(question.lower().split())
        if key not in self.understood:
            reply = await self.request(questions.PICK, {"lookups": questions.catalogue(), "players": story.players(),
                                                        "question": question}, temperature=0)
            if reply is None:
                return None
            if len(self.understood) >= 1000:
                self.understood.clear()
            self.understood[key] = questions.clean(reply.get("lookups"), story)
        return self.understood[key]

    # ---- highlights at the end of an innings ----

    def innings_over(self, ball):
        if self.settings.groq_key and not self.innings.full():
            self.innings.put_nowait(ball)

    async def pick_highlights(self, facts):
        reply = await self.request(HIGHLIGHTS, {"sentences": dict(enumerate(facts))})
        picks = reply and reply.get("picks")
        if (isinstance(picks, list) and len(picks) == 3 and all(type(n) is int and 0 <= n < len(facts) for n in picks)
                and len(set(picks)) == 3 and 0 in picks):
            return picks
        return None

    async def sum_up(self, ball):
        """The AI's highlights for a finished innings, or None to keep the standard ones.

        Free AI calls are few, so on the live site it chooses once an hour for each kind of innings,
        and that choice is used for the innings in between."""
        facts = ball["highlights"]
        kind, source = (ball["innings"], len(facts)), "cached_order"
        if time.monotonic() >= self.next_order.get(kind, 0):
            picks = await self.pick_highlights(facts)
            if self.settings.production:
                self.next_order[kind] = time.monotonic() + (3600 if picks else 600)
            if picks:
                self.order[kind], source = picks, "groq_selection"
        if source == "groq_selection" or (kind in self.order and self.settings.production):
            return {"summary": [facts[n] for n in self.order[kind]], "summary_source": source}
        return None

    async def run(self):
        """One innings after the other, in the background, so that no ball ever waits for the AI."""
        while True:
            ball = await self.innings.get()
            try:
                if picked := await self.sum_up(ball):
                    await asyncio.to_thread(save_summary, self.db, ball, picked)
                    self.publish(summary_of(ball, picked))
            except Exception:
                logging.exception("No AI highlights for ball %s", ball["seq"])
            finally:
                self.innings.task_done()


def save_summary(db, ball, picked):
    with db.transaction(write=True) as conn:
        conn.execute("""INSERT INTO insights(match_id,seq,payload) VALUES (?,?,?)
                        ON CONFLICT(match_id,seq) DO UPDATE SET payload=excluded.payload""",
                     (ball["matchId"], ball["seq"], json.dumps(picked)))


def recent_summaries(db, match):
    """The highlights of the last few innings, newest first."""
    with db.transaction() as conn:
        if not conn.execute("SELECT seq FROM matches WHERE id=?", (match,)).fetchone():
            raise HTTPException(404, "Match not found")
        rows = conn.execute("""SELECT b.payload, i.payload AS picked FROM balls b
            LEFT JOIN insights i ON i.match_id=b.match_id AND i.seq=b.seq
            WHERE b.match_id=? AND b.seq>(SELECT seq-1200 FROM matches WHERE id=?) AND b.payload LIKE ?
            ORDER BY b.seq DESC LIMIT 6""", (match, match, '%"summary":%')).fetchall()
    return {"summaries": [summary_of(json.loads(row["payload"]), row["picked"] and json.loads(row["picked"])) for row in rows]}
