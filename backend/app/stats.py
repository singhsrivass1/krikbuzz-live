"""Facts worked out from the stored balls. "Ask the match" can only answer with these.

Each function below takes the Story (the match as stored) and returns a finished sentence, or
None when there is no such fact yet. No AI is involved here, so every number is real.
"""
import asyncio
import json
from functools import cached_property

from fastapi import HTTPException

from .cricket import LOOKS, OVERS, TEAMS, TEAM_NAMES, result_text, scoreboard
from .predictions import standings, window

LOOKUPS = {}
RECENT = 40  # balls that come with the scorecard, so that the page can show commentary at once


def lookup(about, needs=None):
    """Register a function that answers one kind of question. `needs` is "player" or "over"."""
    def add(function):
        LOOKUPS[function.__name__] = {"answer": function, "about": about, "needs": needs}
        return function
    return add


def read_story(db, match):
    """The match being played, with every ball of it, and the last ball of the match before."""
    with db.transaction() as conn:
        row = conn.execute("SELECT seq,state FROM matches WHERE id=?", (match,)).fetchone()
        if row is None:
            raise HTTPException(404, "Match not found")
        state = json.loads(row["state"])
        balls = conn.execute("SELECT payload FROM balls WHERE match_id=? AND cycle=? ORDER BY seq",
                             (match, state["cycle"])).fetchall()
        before = conn.execute("SELECT payload FROM balls WHERE match_id=? AND cycle=? ORDER BY seq DESC LIMIT 1",
                              (match, state["cycle"] - 1)).fetchone()
        story = Story(row["seq"], state, [json.loads(ball["payload"]) for ball in balls],
                      json.loads(before["payload"]) if before else None)
        if story.innings_end:
            picked = conn.execute("SELECT payload FROM insights WHERE match_id=? AND seq=?",
                                  (match, story.innings_end["seq"])).fetchone()
            story.summary = summary_of(story.innings_end, picked and json.loads(picked["payload"]))
        story.standings = standings(conn, match, state["cycle"])
    return story


class Stories:
    """The newest Story of each match. A crowd that asks between two balls shares one database read."""

    def __init__(self, db, hub):
        self.db, self.hub, self.newest = db, hub, {}
        self.loading = asyncio.Lock()

    async def get(self, match):
        try:
            history, seq = await self.hub.history(match)
        except KeyError:
            raise HTTPException(404, "Match not found")
        if match not in self.newest or self.newest[match].seq < seq:
            async with self.loading:
                if match not in self.newest or self.newest[match].seq < seq:  # not loaded while we waited
                    story = await asyncio.to_thread(read_story, self.db, match)
                    await history.catch_up()
                    story.recent = [text async for page in history.pages(max(0, story.seq - RECENT), story.seq) for text in page]
                    self.newest[match] = story
        return self.newest[match]


class Card:
    """One innings, added up ball by ball."""

    def __init__(self, team, bowling_team, balls):
        self.team, self.bowling_team, self.balls = team, bowling_team, balls
        self.batters, self.bowlers, self.overs = {}, {}, {}
        for ball in balls:
            bat = self.batters.setdefault(ball["batter"], {"runs": 0, "balls": 0, "fours": 0, "sixes": 0, "out": None})
            bat["runs"] += ball["bat_runs"]
            bat["balls"] += ball["extra"] != "wide"
            bat["fours"] += ball["bat_runs"] == 4
            bat["sixes"] += ball["bat_runs"] == 6
            if ball["wicket"]:
                bat["out"] = ball
            for tally in (self.bowlers.setdefault(ball["bowler"], {"runs": 0, "balls": 0, "wickets": 0}),
                          self.overs.setdefault(ball["over"], {"bowler": ball["bowler"], "runs": 0, "balls": 0, "wickets": 0})):
                tally["runs"] += ball["runs"]
                tally["balls"] += ball["legal"]
                tally["wickets"] += ball["wicket"]


class Story:
    def __init__(self, seq, state, balls, before=None):
        self.seq, self.state, self.balls, self.before = seq, state, balls, before
        self.now = scoreboard(state)
        self.cards = [Card(TEAM_NAMES[n - 1], TEAM_NAMES[2 - n], [ball for ball in balls if ball["innings"] == n])
                      for n in range(1, state["innings"] + 1)]
        self.card = self.cards[-1]  # the innings being played
        self.innings_end = next((ball for ball in [*reversed(balls), before] if ball and "summary" in ball), None)
        self.summary = self.standings = None
        self.recent = []  # the newest balls as JSON text, also those of the match before

    def players(self):
        return [name for team in TEAMS.values() for name in team]

    def crease(self):
        names = TEAMS[self.now["batting_team"]]
        return names[self.state["striker"]], names[self.state["non_striker"]]

    def batting(self, player):
        """(numbers, card) for a batter. Someone who has not faced a ball yet has 0 off 0."""
        for card in self.cards:
            if player in card.batters:
                return card.batters[player], card
        if player in self.crease():
            return {"runs": 0, "balls": 0, "fours": 0, "sixes": 0, "out": None}, self.card
        return None, None

    def bowling(self, player):
        return next(((card.bowlers[player], card) for card in self.cards if player in card.bowlers), (None, None))

    @cached_property
    def scorecard(self):
        """Everything the page needs to start, as JSON text. Worked out once for all who open it at this ball."""
        return json.dumps(overview(self))[:-1] + ', "balls": [' + ",".join(self.recent) + "]}"


def many(count, word):
    return f"{count} {word if count == 1 else word + ('es' if word.endswith('x') else 's')}"


def overs_text(balls):
    return f"{balls // 6}.{balls % 6}"


def batter_text(bat):
    extra = f" ({many(bat['fours'], 'four')}, {many(bat['sixes'], 'six')})" if bat["fours"] or bat["sixes"] else ""
    return f"{bat['runs']}{'' if bat['out'] else '*'} off {many(bat['balls'], 'ball')}{extra}"


def bowler_text(bowl):
    return f"{bowl['wickets']}/{bowl['runs']} in {overs_text(bowl['balls'])} overs"


def how_out_text(ball):
    return ball.get("how_out") or f"out to {ball['bowler']}"  # balls stored before 26 December don't say how


def finished(s):
    return result_text(s.now)


def last_result(s):
    """How the match before this one ended."""
    return result_text(s.before["scoreboard"]) if s.before else None


def stand(card):
    """Runs and balls since the last wicket of an innings."""
    last_out = max((n for n, ball in enumerate(card.balls) if ball["wicket"]), default=-1)
    balls = card.balls[last_out + 1:]
    return {"runs": sum(ball["runs"] for ball in balls), "balls": sum(ball["extra"] != "wide" for ball in balls)}


# ---- the full scorecard ------------------------------------------------------------------

def overview(s):
    """What the page needs to draw both innings. After that it adds every live ball itself."""
    return {"seq": s.seq, "cycle": s.state["cycle"], "innings": s.state["innings"], "result": finished(s),
            "last_result": last_result(s), "next_over": window(s.state), "summary": s.summary,
            "standings": s.standings,
            "teams": [{"name": name, **LOOKS[name]} for name in TEAM_NAMES], "scorecards": [details(s, card) for card in s.cards]}


def details(s, card):
    playing = card is s.card
    board = s.now if playing else card.balls[-1]["scoreboard"]
    crease = s.crease() if playing else card.balls[-1].get("crease") or (None, None)
    waiting = {name: {"runs": 0, "balls": 0, "fours": 0, "sixes": 0, "out": None}  # at the crease, but no ball faced yet
               for name in crease if name and name not in card.batters}
    batters = sorted((card.batters | waiting).items(), key=lambda item: TEAMS[card.team].index(item[0]))
    return {
        "innings": board["innings"], "team": card.team, "runs": board["runs"], "wickets": board["wickets"],
        "overs": board["overs"], "rate": board["run_rate"], "target": board["target"], "complete": board["complete"],
        "striker": crease[0], "non_striker": crease[1], "partnership": stand(card),
        "extras": sum(ball["runs"] - ball["bat_runs"] for ball in card.balls),
        "batters": [{"name": name, "runs": bat["runs"], "balls": bat["balls"], "fours": bat["fours"], "sixes": bat["sixes"],
                     "out": bat["out"] and how_out_text(bat["out"])} for name, bat in batters],
        "bowlers": [{"name": name, **bowl} for name, bowl in card.bowlers.items()],
        "over_by_over": [[over["runs"], over["wickets"]] for _, over in sorted(card.overs.items())]}


def highlights(card):
    """What happened in a finished innings, as sentences. The AI picks the three that matter most."""
    board, overs = card.balls[-1]["scoreboard"], card.overs
    facts = [f"{card.team} made {board['runs']}/{board['wickets']} in {board['overs']} overs.",
             f"{result_text(board) or card.bowling_team + ' need ' + many(board['runs'] + 1, 'run') + ' to win'}."]
    name, bat = max(card.batters.items(), key=lambda item: item[1]["runs"])
    if bat["runs"]:
        facts.append(f"{name} top-scored with {batter_text(bat)}.")
    name, bowl = min(card.bowlers.items(), key=lambda item: (-item[1]["wickets"], item[1]["runs"]))
    if bowl["wickets"]:
        facts.append(f"{name} was the best bowler, with {bowler_text(bowl)}.")
    number = max(overs, key=lambda number: overs[number]["runs"])
    facts.append(f"The biggest over was over {number + 1}, with {many(overs[number]['runs'], 'run')} off {overs[number]['bowler']}.")
    if len(overs) > 6:
        runs, wickets = (sum(overs[number][key] for number in range(6)) for key in ("runs", "wickets"))
        facts.append(f"The powerplay brought {many(runs, 'run')} {'for ' + many(wickets, 'wicket') if wickets else 'without a wicket'}.")
    if len(overs) == OVERS:
        facts.append(f"The last five overs brought {many(sum(overs[number]['runs'] for number in range(15, 20)), 'run')}.")
    facts.append(f"{card.team} hit {boundary_text(card)}.")
    return facts


def recap(balls):
    """Added to the last ball of an innings: all its highlights, and the three to show until the AI has chosen."""
    board = balls[-1]["scoreboard"]
    facts = highlights(Card(board["batting_team"], board["bowling_team"], balls))
    return {"highlights": facts, "summary": facts[:3], "summary_source": "fallback"}


def summary_of(ball, picked=None):
    """The innings highlights as fans get them. `picked` is what the AI chose, once it has."""
    chosen = picked if picked and picked.get("summary") else ball
    return {"type": "summary", "matchId": ball["matchId"], "ball_seq": ball["seq"], "cycle": ball["cycle"],
            "innings": ball["innings"], "summary": chosen["summary"], "summary_source": chosen["summary_source"]}


def boundary_text(card):
    fours, sixes = (sum(bat[key] for bat in card.batters.values()) for key in ("fours", "sixes"))
    return f"{many(fours, 'four')} and {many(sixes, 'six')}"


# ---- the questions -----------------------------------------------------------------------

@lookup("current score, how the match stands")
def score(s):
    now = s.now
    text = f"{now['batting_team']} are {now['runs']}/{now['wickets']} after {now['overs']} overs against {now['bowling_team']}."
    if finished(s):
        return f"{text} {finished(s)}."
    return f"{text} {chase(s)}" if now["target"] else text


def chase(s):
    left = OVERS * 6 - s.now["legal_balls"]
    return f"They need {many(s.now['target'] - s.now['runs'], 'run')} off {many(left, 'ball')} to win."


@lookup("top scorer, most runs, best batter of the match")
def top_scorer(s):
    best, here = best_batters(s.cards), best_batters([s.card])
    if not best:
        return "Nobody has scored yet."
    return f"Top scorer of this match: {best}." + (f" In this innings: {here}." if here and here != best else "")


def best_batters(cards):
    everyone = [(bat, name, card) for card in cards for name, bat in card.batters.items()]
    high = max((bat["runs"] for bat, _, _ in everyone), default=0)
    return high and " and ".join(f"{name} ({card.team}) with {batter_text(bat)}" for bat, name, card in everyone if bat["runs"] == high)


@lookup("most wickets, best bowler of the match")
def top_bowler(s):
    found = [(bowl, name, card) for card in s.cards for name, bowl in card.bowlers.items() if bowl["wickets"]]
    if not found:
        return "Nobody has taken a wicket yet."
    bowl, name, card = min(found, key=lambda item: (-item[0]["wickets"], item[0]["runs"]))
    return f"{name} ({card.bowling_team}) has the best figures: {bowler_text(bowl)}."


@lookup("runs, balls, fours, sixes or strike rate of one batter", needs="player")
def batter(s, player):
    bat, card = s.batting(player)
    if not bat:
        return f"{player} has not batted in this match."
    strike = f", strike rate {100 * bat['runs'] / bat['balls']:.1f}" if bat["balls"] else ""
    return f"{player} ({card.team}) has {batter_text(bat)}{strike}."


@lookup("overs, runs, wickets or economy of one bowler", needs="player")
def bowler(s, player):
    bowl, card = s.bowling(player)
    if not bowl:
        return f"{player} has not bowled in this match."
    economy = f", economy {6 * bowl['runs'] / bowl['balls']:.2f}" if bowl["balls"] else ""
    return f"{player} ({card.bowling_team}) has {bowler_text(bowl)}{economy}."


@lookup("who got one batter out and when, or whether they are still batting", needs="player")
def how_out(s, player):
    bat, _ = s.batting(player)
    if not bat:
        return f"{player} has not batted in this match."
    if not bat["out"]:
        return f"{player} is not out on {bat['runs']}."
    return f"{player} was {how_out_text(bat['out'])} for {bat['runs']}, in over {bat['out']['over'] + 1}."


@lookup("current run rate")
def run_rate(s):
    return f"{s.now['batting_team']} are scoring at {s.now['run_rate']} runs an over." if s.now["legal_balls"] else None


@lookup("required run rate in the chase")
def required_rate(s):
    left = OVERS * 6 - s.now["legal_balls"]
    if not s.now["target"]:
        return "There is no required rate in the first innings."
    if finished(s):
        return f"{finished(s)}."
    return f"{s.now['batting_team']} need {6 * (s.now['target'] - s.now['runs']) / left:.2f} runs an over."


@lookup("the target, or how many runs are needed to win")
def target(s):
    if not s.now["target"]:
        return "No target yet: this is the first innings."
    return f"The target is {s.now['target']}. " + (f"{finished(s)}." if finished(s) else chase(s))


@lookup("wickets fallen, or wickets left")
def wickets(s):
    return f"{s.now['batting_team']} have lost {many(s.now['wickets'], 'wicket')}, with {10 - s.now['wickets']} left."


@lookup("overs bowled, or overs left")
def overs(s):
    left = overs_text(OVERS * 6 - s.now["legal_balls"])
    return f"{s.now['overs']} overs have been bowled, with {left} left in this innings."


@lookup("number of fours and sixes, boundaries")
def boundaries(s):
    return "; ".join(f"{card.team}: {boundary_text(card)}" for card in s.cards) + "."


@lookup("batter with the most sixes")
def most_sixes(s):
    everyone = {name: bat["sixes"] for card in s.cards for name, bat in card.batters.items()}
    high = max(everyone.values(), default=0)
    best = " and ".join(name for name, sixes in everyone.items() if sixes == high)
    return f"Most sixes: {best}, with {high}." if high else "No sixes yet."


@lookup("dot balls: how many balls brought no run")
def dot_balls(s):
    dots = sum(ball["runs"] == 0 for ball in s.card.balls)
    return f"{many(dots, 'dot ball')} in this innings, out of {many(len(s.card.balls), 'ball')}."


@lookup("extras: wides and no-balls")
def extras(s):
    wides, no_balls = (sum(ball["extra"] == kind for ball in s.card.balls) for kind in ("wide", "no_ball"))
    return f"{many(wides + no_balls, 'extra')} in this innings: {many(wides, 'wide')} and {many(no_balls, 'no-ball')}."


@lookup("who is batting now, batters at the crease")
def at_the_crease(s):
    if s.state["complete"]:
        return "The innings has just ended, so nobody is at the crease."
    striker, other = s.crease()
    return (f"{striker} is on strike with {batter_text(s.batting(striker)[0])}. "
            f"{other} is at the other end with {batter_text(s.batting(other)[0])}.")


@lookup("the partnership between the two current batters")
def partnership(s):
    if s.state["complete"]:
        return "The innings has just ended, so there is no partnership now."
    together = stand(s.card)
    return f"{' and '.join(s.crease())} have added {together['runs']} off {many(together['balls'], 'ball')}."


@lookup("who is bowling now, or who bowled last")
def current_bowler(s):
    return bowler(s, s.card.balls[-1]["bowler"]) if s.card.balls else None


@lookup("what happened on the last ball")
def last_ball(s):
    if not s.balls:
        return None
    ball = s.balls[-1]
    return f"Ball {ball['over']}.{ball['ball']}: {ball['commentary']}"


@lookup("the last wicket, who got out most recently")
def last_wicket(s):
    ball = next((ball for ball in reversed(s.balls) if ball["wicket"]), None)
    if not ball:
        return "No wicket has fallen yet."
    runs = ball["scoreboard"]["batters"][ball["batter"]]["runs"]
    return f"{ball['batter']} was the last to go, {how_out_text(ball)} for {runs}, in over {ball['over'] + 1}."


@lookup("runs scored in the most recent finished or running over")
def last_over(s):
    return over_line(s, max(s.card.overs)) if s.card.overs else None


@lookup("runs in one over of this innings, by over number from 1 to 20", needs="over")
def one_over(s, over):
    return over_line(s, over - 1) if over - 1 in s.card.overs else f"Over {over} has not been bowled in this innings."


def over_line(s, number):
    over = s.card.overs[number]
    wickets = f" and {many(over['wickets'], 'wicket')}" if over["wickets"] else ", no wicket"
    return f"Over {number + 1}, bowled by {over['bowler']}: {many(over['runs'], 'run')}{wickets}."


@lookup("the most expensive over, highest scoring over")
def best_over(s):
    if not s.card.overs:
        return None
    return "Highest-scoring over of this innings. " + over_line(s, max(s.card.overs, key=lambda n: s.card.overs[n]["runs"]))


@lookup("score after the first six overs, the powerplay")
def powerplay(s):
    done = [ball for ball in s.card.balls if ball["over"] < 6]
    if not done:
        return None
    line = done[-1]["scoreboard"]
    return f"{line['batting_team']} were {line['runs']}/{line['wickets']} after {line['overs']} overs of the powerplay."


@lookup("the first innings score")
def first_innings(s):
    if s.state["innings"] == 1:
        return "The first innings is still being played. " + score(s)
    line = s.cards[0].balls[-1]["scoreboard"]
    return f"{line['batting_team']} made {line['runs']}/{line['wickets']} in {line['overs']} overs."


@lookup("which teams are playing, who is batting")
def teams(s):
    return f"{s.now['batting_team']} are batting against {s.now['bowling_team']}. This is innings {s.state['innings']}."


@lookup("who won, the result of this match or the previous one")
def result(s):
    if finished(s):
        return f"{finished(s)}."
    before = f" The previous match: {last_result(s)}." if last_result(s) else ""
    return "This match is still being played." + before
