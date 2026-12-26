"""One line of commentary for every ball, written by AI, without ever slowing a ball down.

1. In the background the AI comments on example balls, such as "Ved Singh to Dev Shah, SIX, long-on".
2. blank() turns the names and the place in its lines into blanks: "{batter} sends {bowler} sailing over {place}!"
3. fits() checks such a pattern. lines.json holds the best patterns that the AI wrote while the app was built.
   A new one may only use their words, with the same words next to the blanks. So it cannot bring in a "fifty"
   or a "yorker" that the ball data doesn't know, and the two names cannot swap places.
4. When a ball is bowled, describe() takes the next pattern and fills its blanks from that ball. No AI call is
   needed at that moment, so the line is part of the ball from the start.
"""
import asyncio
import json
import logging
import random
import re
from collections import deque
from pathlib import Path

from .ai import WRITER
from .cricket import CATCHES, CHANCES, OVERS, TEAMS, ZONES

PLENTY = 500        # patterns in all. Then the AI stops writing
EVERY = 30 * 60     # seconds between two AI calls

# kind of ball -> (the result as the AI is told, words of which every line needs one, places the ball can go to)
KINDS = {
    "dot": ("no run", {"no", "dot", "nothing"}, ZONES[0]),
    "one": ("1 run", {"one", "single", "run"}, ZONES[1]),
    "two": ("2 runs", {"two"}, ZONES[2]),
    "three": ("3 runs", {"three"}, ZONES[3]),
    "four": ("FOUR", {"four", "boundary"}, ZONES[4]),
    "six": ("SIX", {"six", "sixer", "maximum"}, ZONES[6]),
    "caught": ("OUT, caught", {"caught"}, [place for place in CATCHES if place]),
    "bowled": ("OUT, bowled", {"bowled", "stumps"}, None),
    "wide": ("wide", {"wide"}, None),
    "no_ball": ("no-ball, 1 extra run", {"no-ball"}, None),
}

INSTRUCTIONS = """You write the ball-by-ball commentary of a cricket website. Your English is natural, correct and lively, never telegram style.
Write one line for each ball. The bowler bowls the ball and the batter hits it, never the other way round.
Facts you don't get, you don't know. So never mention
- the kind of shot (drive, cut, pull, sweep, flick, edge) or of delivery (yorker, bouncer, full, short, slow, line, length),
- what a fielder, the umpire or the crowd does, the score, the over, or what happened before or comes next.
Name the batter and the bowler once each, in full, and the place just as it is given. Never write he, she, his or her.
Say what the ball brought. Use 6 to 16 words. Start the lines in different ways. A boundary or a wicket sounds excited, the rest calm.
The examples show the style. Word your lines differently from them.
Return JSON only, with the lines in the order of the balls: {"lines": ["...", "..."]}"""


def words(line):
    return re.findall(r"\{\w+\}|[a-z]+(?:[-'][a-z]+)*", line.lower())


def neighbours(line):
    """The words next to each blank, such as ("{batter}", "sends")."""
    found = ["", *words(line), ""]
    return {pair for pair in zip(found, found[1:]) if "{" in pair[0] + pair[1]}


PICKED = json.loads(Path(__file__).with_name("lines.json").read_text())
WORDS = {kind: {word for line in lines for word in words(line)} for kind, lines in PICKED.items()}
NEIGHBOURS = {kind: {pair for line in lines for pair in neighbours(line)} for kind, lines in PICKED.items()}


def fits(line, kind):
    """True when a new pattern is safe for every ball of this kind."""
    if not 20 <= len(line) <= 120 or not re.fullmatch(r"[A-Za-z{} ,.!'-]+", line):
        return False
    found = words(line)
    blanks = sorted(word for word in found if word[0] == "{")
    return (blanks in (["{batter}", "{bowler}"], ["{batter}", "{bowler}", "{place}"])
            and line.count("{") + line.count("}") == 2 * len(blanks)
            and not KINDS[kind][1].isdisjoint(found)
            and WORDS[kind].issuperset(found) and NEIGHBOURS[kind] >= neighbours(line))


def blank(line, ball):
    """The AI's line about one example ball, as a pattern for all balls of that kind."""
    line = str(line).replace("\u2011", "-").replace("\u2019", "'")
    for key in ("batter", "bowler", "place"):
        if key in ball:
            line = re.sub(re.escape(ball[key]), "{" + key + "}", line, flags=re.IGNORECASE)
    return line


def fill(line, batter, bowler, place=None):
    text = line.format(batter=batter, bowler=bowler, place=place)
    return re.sub(r"(?:^|[.!] )[a-z]", lambda start: start[0].upper(), text)  # "Fine leg is where ..."


def example(kind):
    """A made-up ball of one kind, as the AI gets it."""
    result, _, places = KINDS[kind]
    batting, bowling = random.sample(list(TEAMS.values()), 2)
    ball = {"bowler": random.choice(bowling[6:]), "batter": random.choice(batting[:8]), "result": result}
    return ball | ({"place": random.choice(places)} if places else {})


def kind_of(ball):
    if ball["wicket"]:
        return "caught" if ball.get("zone") else "bowled"
    return ball["extra"] or {0: "dot", 1: "one", 2: "two", 3: "three", 4: "four", 6: "six"}[ball["bat_runs"]]


def suits(line, place):
    """A line that needs a place needs a ball with one, and "at long-off off Jay Bose" sounds odd."""
    return "{place}" not in line or bool(place) and not ("{place} off" in line and place.endswith("off"))


def moment(ball):
    """What makes this ball special, if anything does. All of it is in the ball's own scoreboard."""
    board, name = ball["scoreboard"], ball["batter"].split()[-1]
    team, total, bat = board["batting_team"], board["runs"], board["batters"][ball["batter"]]
    if "result" in ball:
        return f"{ball['result']}!"
    if board["complete"]:
        return f"{team} are all out for {total}." if board["wickets"] == 10 else f"{team} finish on {total}/{board['wickets']}."
    if ball["wicket"]:
        return f"{name} made {bat['runs']} off {bat['balls']}." if bat["runs"] else f"A duck for {name}."
    for mark in (100, 50):
        if bat["runs"] - ball["bat_runs"] < mark <= bat["runs"]:
            return f"That's {mark} for {name}, off {bat['balls']} balls!"
    if board["target"] and board["legal_balls"] >= OVERS * 6 - 6:
        return f"{team} need {board['target'] - total} off {OVERS * 6 - board['legal_balls']}."
    if total // 50 > (total - ball["runs"]) // 50:
        return f"That's {total // 50 * 50} up for {team}."
    return ""


class Commentary:
    def __init__(self, db=None, ai=None):
        self.db, self.ai = db, ai
        self.lines = {kind: deque(lines) for kind, lines in PICKED.items()}

    def load(self):
        """The patterns that the AI added in earlier runs. One that the check refuses by now is deleted."""
        with self.db.transaction(write=True) as conn:
            for kind, line in [(row["kind"], row["line"]) for row in conn.execute("SELECT kind,line FROM phrases")]:
                if kind in KINDS and fits(line, kind) and line not in PICKED[kind]:
                    self.lines[kind].append(line)
                else:
                    conn.execute("DELETE FROM phrases WHERE kind=? AND line=?", (kind, line))
        for lines in self.lines.values():
            random.shuffle(lines)

    def describe(self, ball):
        """The commentary for a ball. This runs while the ball is being stored, so it must be instant."""
        source = "groq_template"
        if ball["extra"] == "no_ball" and ball["bat_runs"]:
            text, source = f"No-ball by {ball['bowler']}, and {ball['batter']} hits it for {ball['bat_runs']}.", "fallback"
        else:
            lines, place = self.lines[kind_of(ball)], ball.get("zone")
            for _ in range(len(lines)):  # every pattern is used before the first one comes back
                lines.rotate(-1)
                if suits(lines[-1], place):
                    break
            text = fill(lines[-1], ball["batter"], ball["bowler"], place)
        found = {"commentary": text, "commentary_source": source}
        if special := moment(ball):
            found |= {"commentary": f"{text} {special}", "moment": special}  # the page shows it in bold
        return found

    async def write_more(self):
        """One AI call: comments on 14 example balls. Returns the patterns that passed the check and are new."""
        # Most of them are of the kinds whose patterns come back soonest, such as dots and singles.
        repeats = [CHANCES.get(kind, CHANCES["wicket"] / 2) / len(self.lines[kind]) for kind in KINDS]
        kinds = random.choices(list(KINDS), weights=repeats, k=14)
        balls = [example(kind) for kind in kinds]
        styles = [ball | {"line": fill(random.choice(PICKED[kind]), ball["batter"], ball["bowler"], ball.get("place"))}
                  for kind in KINDS for ball in [example(kind)]]
        answer = await self.ai.ask(INSTRUCTIONS, {"examples": styles, "balls": balls}, models=(WRITER,), seconds=60,
                                   reasoning_effort="low", max_completion_tokens=5500)
        lines = answer.get("lines") if answer else None
        found = []
        for kind, ball, line in zip(kinds, balls, lines if isinstance(lines, list) else []):
            pattern = blank(line, ball)
            if fits(pattern, kind) and pattern not in self.lines[kind]:
                self.lines[kind].append(pattern)
                found.append((kind, pattern))
        if found:
            await asyncio.to_thread(self.save, found)
        return found

    def save(self, found):
        with self.db.transaction(write=True) as conn:
            for kind, line in found:
                conn.execute("INSERT INTO phrases(kind,line) VALUES (?,?) ON CONFLICT DO NOTHING", (kind, line))

    async def keep_writing(self):
        """Runs in the background until there are plenty of patterns."""
        while sum(map(len, self.lines.values())) < PLENTY:
            try:
                await self.write_more()
            except Exception:
                logging.exception("New commentary could not be saved")
            await asyncio.sleep(EVERY)
