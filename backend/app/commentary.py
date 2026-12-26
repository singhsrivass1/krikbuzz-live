"""One line of commentary for every ball, written by AI, without ever slowing a ball down.

1. In the background the AI writes sentence patterns, one kind of ball at a time, such as
   "{batter} launches {bowler} over {zone} for six!" It is only told the kind of ball. It never
   sees a name, a score or a real ball.
2. fits() checks each pattern: it says the right result, it has both names once, and every other
   word is on the lists below. A word that is not listed, like "fifty" or "yorker", could claim
   something the ball data doesn't say, so that pattern is thrown away.
3. When a ball is bowled, describe() takes a saved pattern and fills the blanks from that ball.
   No AI call is needed at that moment, so the line is part of the ball from the start.
"""
import asyncio
import logging
import random
import re
from collections import deque

ENOUGH, FULL = 8, 30               # patterns per kind of ball: hurry until ENOUGH, stop at FULL
SOON, LATER, PAUSE = 30, 5400, 3600  # seconds between AI calls: at first, after that, and when they keep failing

# kind of ball -> (what the AI is told, words of which one must be used, words that may be used)
KINDS = {
    "dot": ("no run", "no dot nothing", "run runs defends blocks"),
    "one": ("one run", "single one", "run jog jogs trot trots"),
    "two": ("two runs", "two couple", "run runs hustle hustles hurry sprint"),
    "three": ("three runs", "three", "run runs hustle hustles hurry sprint"),
    "four": ("four runs, a boundary", "four boundary", "runs rope fence flies rockets"),
    "six": ("six runs, over the rope", "six", "runs rope fence flies rockets sails soars high sky air"),
    "caught": ("wicket: the batter is caught", "caught catch", "out gone wicket departs high air"),
    "bowled": ("wicket: the batter is bowled", "bowled stumps", "out gone wicket departs"),
    "wide": ("a wide, which gives an extra run", "wide", "extra run"),
    "no_ball": ("a no-ball, which gives an extra run", "no-ball", "extra run"),
}
NO_ZONE = {"bowled", "wide", "no_ball"}  # these balls have no place on the field
WICKETS = {"caught", "bowled"}

# Words that claim nothing by themselves. The AI gets these lists, and nothing else is accepted.
JOINING = """a an and the it that this is with for from of off to at in into on by up down over past through towards along
    across between beyond near all as but then just so too here there back away they both what how about oh yes well straight
    other it's that's there's here's what's"""
BATTING = """play hit send work guide push place find lift launch smash slam crack hammer thump power tap nudge steer
    stroke blast clear ease muscle knock dispatch deposit crunch smack belt whack time"""
BOWLING = "bowls delivers steams charges glides"
EITHER = """come go get give let keep make take bring look watch wait see run race speed travel cross reach meet step lean
    collect reward start answer enjoy pick strikes striking has"""
QUALITY = """clean crisp sweet neat soft gentle gently firm hard quick easy easily safe calm big huge massive mighty long lovely
    great good superb brilliant beautiful gorgeous tidy tight quiet smart clever simple simply powerful strong confident
    solid handsome stylish elegant classy pure perfect smooth bold careful watchful patient effortless fierce"""
THINGS = "ball bat shot stroke gap field grass ground way timing style class touch hand control care patience distance end job effort"


def forms(words):
    """Every word with its everyday endings, such as play, plays, played and playing."""
    return {form for word in words.split() for form in (
        word, word + "s", word + "es", word + "d", word + "ed", word + "ly", word + "ing", word[:-1] + "ing",
        word + word[-1] + "ing", word + word[-1] + "ed")}


HITS, BOWLS = forms(BATTING), set(BOWLING.split())
WORDS = set(JOINING.split()) | HITS | BOWLS | forms(EITHER) | forms(QUALITY) | forms(THINGS)

# Used until the AI has written its own, and whenever none of those fits.
STANDARD = {
    "dot": ["{batter} plays {bowler} to {zone}, no run.", "{bowler} keeps it tight and {batter} gets nothing.",
            "Dot ball. {bowler} gives {batter} nothing to hit."],
    "one": ["{batter} works {bowler} to {zone} for a single.", "{batter} pushes {bowler} towards {zone} and they cross for one.",
            "{batter} takes a quick single off {bowler}."],
    "two": ["{batter} places {bowler} past {zone} and they come back for two.", "{batter} finds the gap off {bowler}, two runs.",
            "Good running by {batter}, two off {bowler}."],
    "three": ["{batter} sends {bowler} past {zone} and they run three.", "{batter} finds a big gap off {bowler}, three runs."],
    "four": ["{batter} sends {bowler} racing through {zone} for four!", "{batter} finds the boundary off {bowler}!",
             "Four! {batter} hits {bowler} hard and clean."],
    "six": ["{batter} launches {bowler} over {zone} for six!", "Six! {batter} sends {bowler} high over {zone}.",
            "{batter} clears the rope off {bowler}, a huge six!"],
    "caught": ["{batter} lifts {bowler} to {zone} and is caught.", "Out! {batter} is caught at {zone}, a big wicket by {bowler}.",
               "{bowler} gets the wicket, {batter} is caught at {zone}."],
    "bowled": ["Bowled! {bowler} gets {batter}.", "{bowler} hits the stumps and {batter} is gone!", "{batter} is bowled by {bowler}."],
    "wide": ["Wide by {bowler}, and {batter} gets an extra run.", "{bowler} bowls it wide and {batter} watches it go."],
    "no_ball": ["No-ball by {bowler}, and {batter} gets an extra run.", "{bowler} gives {batter} an extra run with a no-ball."],
}

INSTRUCTIONS = """Write lively live commentary for cricket fans in India.
You get one kind of ball as JSON. Write 12 different lines for it, 6 to 16 words each. Rules:
- Every line has the blanks {batter} and {bowler}, each exactly once. {bowler} bowls and {batter} bats. Never write a name.
- If "zone" is true, most lines also use the blank {zone}, a place on the field, right after to, towards, through, past, over, at or near.
  Never write "{zone} off".
- Every line says the result with one of the words in "say".
- Every other word comes from "words". Endings such as -s, -ed and -ing are fine. No digits.
- You know nothing else about the ball: not the kind of shot or delivery, the score, the over or the crowd.
Return JSON only: {"lines": ["...", "..."]}"""


def kind_of(ball):
    if ball["wicket"]:
        return "caught" if ball.get("zone") else "bowled"
    return ball["extra"] or {0: "dot", 1: "one", 2: "two", 3: "three", 4: "four", 6: "six"}[ball["bat_runs"]]


def fits(line, kind):
    """True when a pattern is safe for every ball of this kind."""
    if not isinstance(line, str) or not 20 <= len(line) <= 140 or not re.fullmatch(r"[A-Za-z{} ,.!:;'\u2013\u2014-]+", line):
        return False
    text, (_, say, also) = line.lower(), KINDS[kind]
    blanks = re.findall(r"\{(\w+)\}", text)
    if sorted(blanks) not in (["batter", "bowler"], ["batter", "bowler", "zone"]) or text.count("{") + text.count("}") != 2 * len(blanks):
        return False
    if "zone" in blanks and (kind in NO_ZONE or not re.search(r"\b(?:to|towards|through|past|over|at|near) \{zone\}(?! off)", text)):
        return False  # "{zone} off" would read "at long-off off Jay Bose"
    words = set(re.findall(r"[a-z]+(?:[-'][a-z]+)*", re.sub(r"\{\w+\}", " ", text)))
    if not words & set(say.split()) or not words <= WORDS | set(say.split()) | set(also.split()):
        return False
    # The two must not swap roles, as in "{bowler} hits {batter} for four". So look at the word after each name.
    after = dict(re.findall(r"\{(batter|bowler)\} (\w+)", text))
    if kind in WICKETS:
        return (after.get("bowler") not in {"is", "goes", "departs", "lifts", "sends", "plays"}
                and after.get("batter") not in BOWLS | {"to", "gets", "takes", "strikes", "hits"})
    hits = HITS - {"sends"} if kind in NO_ZONE else HITS  # a bowler can send it wide
    return (after.get("bowler") not in hits and after.get("batter") not in BOWLS | {"to"}
            and not re.search(r"\{batter\} (?:runs|comes) in\b", text))


def pick(lines, ball):
    """The next pattern that this ball can fill. Every pattern is used before the first one comes back."""
    for _ in range(len(lines)):
        lines.rotate(-1)
        if ball.get("zone") or "{zone}" not in lines[-1]:
            text = lines[-1].format(batter=ball["batter"], bowler=ball["bowler"], zone=ball.get("zone"))
            return text[0].upper() + text[1:]
    return None


class Commentary:
    def __init__(self, db=None, ask_ai=None):
        self.db, self.ask_ai = db, ask_ai
        self.standard = {kind: deque(lines) for kind, lines in STANDARD.items()}
        self.written = {kind: deque(maxlen=FULL) for kind in KINDS}  # by the AI

    def load(self):
        """The AI's patterns from earlier runs, so that a restart costs no AI calls."""
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT kind,line FROM phrases").fetchall()
        random.shuffle(rows)
        for row in rows:
            if row["kind"] in KINDS and fits(row["line"], row["kind"]):
                self.written[row["kind"]].append(row["line"])

    def describe(self, ball):
        """The commentary for a ball. This runs while the ball is being stored, so it must be instant."""
        if ball["extra"] == "no_ball" and ball["bat_runs"]:
            text = f"No-ball by {ball['bowler']}, and {ball['batter']} hits it for {ball['bat_runs']}."
            return {"commentary": text, "commentary_source": "fallback"}
        kind = kind_of(ball)
        if text := pick(self.written[kind], ball):
            return {"commentary": text, "commentary_source": "groq_template"}
        return {"commentary": pick(self.standard[kind], ball), "commentary_source": "fallback"}

    async def write_more(self, kind):
        """One AI call for one kind of ball. Returns how many new patterns passed the check."""
        result, say, also = KINDS[kind]
        answer = await self.ask_ai(INSTRUCTIONS, {
            "result": result, "zone": kind not in NO_ZONE, "say": say.split(), "examples": STANDARD[kind],
            "words": " ".join([JOINING, BATTING, BOWLING, EITHER, QUALITY, THINGS, also]).split(),
        }, seconds=15, max_completion_tokens=1500)
        lines = answer.get("lines") if isinstance(answer, dict) else None
        lines = [str(line).replace("\u2019", "'") for line in lines] if isinstance(lines, list) else []
        fresh = {line for line in lines if fits(line, kind)} - set(self.written[kind])
        if fresh:
            await asyncio.to_thread(self.save, kind, fresh)
            self.written[kind].extend(fresh)
        return len(fresh)

    def save(self, kind, lines):
        with self.db.transaction(write=True) as conn:
            for line in lines:
                conn.execute("INSERT INTO phrases(kind,line) VALUES (?,?) ON CONFLICT DO NOTHING", (kind, line))

    async def keep_writing(self):
        """Runs in the background: soon after the first start some patterns for every kind, then slowly more."""
        misses = 0
        for enough, wait in ((ENOUGH, SOON), (FULL, LATER)):
            while short := [kind for kind in KINDS if len(self.written[kind]) < enough]:
                for kind in short:
                    try:
                        found = await self.write_more(kind)
                    except Exception:
                        logging.exception("New commentary lines could not be saved")
                        found = 0
                    misses = 0 if found else misses + 1
                    await asyncio.sleep(PAUSE if misses >= 3 else wait)
