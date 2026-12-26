"""Answers for "Ask the match", and the highlights of a finished innings.

In this file the AI only makes choices: which statistics answer a question, and which three facts
sum up an innings. Code works out every sentence from the stored balls.
"""
import asyncio
import json
import logging

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import questions
from .ai import SMALL, WRITER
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
    def __init__(self, db, ai, stories, publish):
        self.db, self.ai, self.stories, self.publish = db, ai, stories, publish
        self.understood = {}   # question -> a task that finds the statistics for it, so a popular question costs one AI call
        self.innings = asyncio.Queue(32)  # finished innings that wait for the AI's choice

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
        """The statistics that answer a question, or None while there is no AI."""
        key = " ".join(question.lower().split())
        if key not in self.understood:
            if len(self.understood) >= 1000:
                self.understood.clear()
            self.understood[key] = asyncio.create_task(self.pick_lookups(question, story))
        found = await asyncio.shield(self.understood[key])  # everyone who asks this now waits for the same call
        if found is None:
            self.understood.pop(key, None)  # the next person tries again
        return found

    async def pick_lookups(self, question, story):
        """The AI picks from the list of statistics. It sees the question, but never the score."""
        reply = await self.ai.ask(questions.PICK, {"lookups": questions.catalogue(), "players": story.players(),
                                                   "teams": questions.TEAM_NAMES, "question": question}, temperature=0)
        return None if reply is None else questions.clean(reply.get("lookups"), story)

    # ---- highlights at the end of an innings ----

    def innings_over(self, ball):
        if not self.innings.full():
            self.innings.put_nowait(ball)

    async def sum_up(self, facts):
        """The three facts that the AI picks, or None to keep the standard ones."""
        reply = await self.ai.ask(HIGHLIGHTS, {"sentences": dict(enumerate(facts))}, models=(SMALL, WRITER), seconds=10)
        picks = reply and reply.get("picks")
        if (isinstance(picks, list) and len(picks) == 3 and all(type(n) is int and 0 <= n < len(facts) for n in picks)
                and len(set(picks)) == 3 and 0 in picks):
            return {"summary": [facts[n] for n in picks], "summary_source": "groq_selection"}
        return None

    async def run(self):
        """One innings after the other, in the background, so that no ball ever waits for the AI."""
        while True:
            ball = await self.innings.get()
            try:
                if picked := await self.sum_up(ball["highlights"]):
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
