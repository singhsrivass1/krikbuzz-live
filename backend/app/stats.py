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
    """Register a function that answers one kind of question. `needs` is "player", "team" or "over"."""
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
            self.overs[ball["over"]]["board"] = ball["scoreboard"]  # how the innings stood after it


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


def stands(card):
    """The partnerships of an innings, in order. After a wicket a new one begins."""
    found = [{"pair": TEAMS[card.team][:2], "runs": 0, "balls": 0}]
    for ball in card.balls:
        found[-1]["runs"] += ball["runs"]
        found[-1]["balls"] += ball["extra"] != "wide"
        if ball["wicket"]:
            found.append({"pair": ball["crease"], "runs": 0, "balls": 0})
    return found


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
        "striker": crease[0], "non_striker": crease[1], "partnership": {key: stands(card)[-1][key] for key in ("runs", "balls")},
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


@lookup("score, wickets, overs, fours and sixes of one of the two teams", needs="team")
def team_score(s, team):
    card = next((card for card in s.cards if card.team == team), None)
    if not card:
        return f"{team} have not batted in this match yet."
    board = s.now if card is s.card else card.balls[-1]["scoreboard"]
    how, when = ("made", "in") if board["complete"] else ("are", "after")
    text = f"{team} {how} {board['runs']}/{board['wickets']} {when} {board['overs']} overs, {board['run_rate']} an over, with {boundary_text(card)}."
    other = next((card for card in s.cards if card.team != team and card.balls), None)
    if other:
        runs, wickets = (sum(bowl[key] for bowl in other.bowlers.values()) for key in ("runs", "wickets"))
        text += f" With the ball they have taken {many(wickets, 'wicket')} for {many(runs, 'run')}."
    return text


@lookup("top scorer, most runs, best batter of the match and of each innings")
def top_scorer(s):
    best = best_batters(s.cards)
    if not best:
        return "Nobody has scored yet."
    return f"Top scorer of this match: {best}." + in_the_other_innings(s, best_batters, best)


def best_batters(cards):
    everyone = [(bat, name, card) for card in cards for name, bat in card.batters.items()]
    high = max((bat["runs"] for bat, _, _ in everyone), default=0)
    return high and " and ".join(f"{name} ({card.team}) with {batter_text(bat)}" for bat, name, card in everyone if bat["runs"] == high)


@lookup("most wickets, best bowler of the match and of each innings")
def top_bowler(s):
    best = best_figures(s.cards)
    if not best:
        return "Nobody has taken a wicket yet."
    return f"Best bowler of this match: {best}." + in_the_other_innings(s, best_figures, best)


def best_figures(cards):
    found = [(bowl, name, card) for card in cards for name, bowl in card.bowlers.items() if bowl["wickets"]]
    if found:
        bowl, name, card = min(found, key=lambda item: (-item[0]["wickets"], item[0]["runs"]))
        return f"{name} ({card.bowling_team}) with {bowler_text(bowl)}"


def in_the_other_innings(s, best_of, best):
    """The best of the innings that the best of the match is not from."""
    others = [(f"{part} innings", best_of([card])) for part, card in zip(("first", "second"), s.cards)]
    return "".join(f" In the {innings}: {here}." for innings, here in others if here and here not in best)


@lookup("best batter and best bowler of one of the two teams", needs="team")
def team_best(s, team):
    batter = best_batters([card for card in s.cards if card.team == team])
    bowler = best_figures([card for card in s.cards if card.bowling_team == team])
    return (f"Best batter: {batter}. " if batter else f"{team} have not scored yet. ") + (
        f"Best bowler: {bowler}." if bowler else f"{team} have not taken a wicket yet.")


@lookup("batter with the highest strike rate, who scores fastest")
def best_strike_rate(s):
    found = [(100 * bat["runs"] / bat["balls"], name, bat) for card in s.cards for name, bat in card.batters.items() if bat["balls"] >= 10]
    if not found:
        return "Nobody has faced 10 balls yet, so a strike rate says little."
    rate, name, bat = max(found, key=lambda item: item[0])
    return f"Highest strike rate, from 10 balls on: {name} with {rate:.1f}, for {batter_text(bat)}."


@lookup("batters who have reached a fifty or a hundred in this match")
def fifties(s):
    found = [f"{name} with {batter_text(bat)}" for card in s.cards for name, bat in card.batters.items() if bat["runs"] >= 50]
    return f"50 or more in this match: {' and '.join(found)}." if found else "Nobody has reached 50 in this match."


@lookup("the most expensive bowler, who has the highest economy or gives away the most runs")
def most_expensive_bowler(s):
    return by_economy(s, max, "Most expensive")


@lookup("the most economical bowler, who has the best economy or gives away the fewest runs")
def most_economical_bowler(s):
    return by_economy(s, min, "Most economical")


def by_economy(s, choose, title):
    found = [(6 * bowl["runs"] / bowl["balls"], name, bowl, card) for card in s.cards
             for name, bowl in card.bowlers.items() if bowl["balls"] >= 6]
    if not found:
        return "Nobody has bowled a full over yet."
    economy, name, bowl, card = choose(found, key=lambda item: item[0])
    return f"{title} bowler of this match: {name} ({card.bowling_team}) with {bowler_text(bowl)}, economy {economy:.2f}."


@lookup("a short summary of the match so far")
def match_summary(s):
    return " ".join([score(s), top_scorer(s), top_bowler(s)])


@lookup("how one player is doing in this match, with bat and ball", needs="player")
def player_summary(s, player):
    found = [batter(s, player)] if s.batting(player)[0] else []
    found += [bowler(s, player)] if s.bowling(player)[0] else []
    return " ".join(found) or f"{player} has not batted or bowled in this match yet."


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
    dots = sum(ball["bowler"] == player and not ball["runs"] for ball in card.balls)
    return f"{player} ({card.bowling_team}) has {bowler_text(bowl)}{economy}, with {many(dots, 'dot ball')}."


@lookup("who got one batter out and when, or whether they are still batting", needs="player")
def how_out(s, player):
    bat, _ = s.batting(player)
    if not bat:
        return f"{player} has not batted in this match."
    if not bat["out"]:
        return f"{player} is not out on {bat['runs']}."
    board = bat["out"]["scoreboard"]
    return (f"{player} was {how_out_text(bat['out'])} for {bat['runs']}, in over {bat['out']['over'] + 1}. "
            f"The score was {board['runs']}/{board['wickets']} then.")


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


@lookup("all batters who are out in this innings, and the score when they fell")
def fall_of_wickets(s):
    wickets = [(ball["scoreboard"], ball["batter"]) for ball in s.card.balls if ball["wicket"]]
    found = [f"{name} for {board['batters'][name]['runs']} ({board['runs']}/{board['wickets']})" for board, name in wickets]
    return f"Out in this innings: {', '.join(found)}." if found else "Nobody is out in this innings yet."


@lookup("overs bowled, or overs left")
def overs(s):
    left = overs_text(OVERS * 6 - s.now["legal_balls"])
    return f"{s.now['overs']} of {OVERS} overs have been bowled, with {left} left in this innings."


@lookup("number of fours and sixes, and the runs from boundaries")
def boundaries(s):
    return " ".join(f"{card.team}: {boundary_text(card)}, {many(sum(ball['bat_runs'] for ball in card.balls if ball['bat_runs'] in (4, 6)), 'run')} "
                    "in boundaries." for card in s.cards)


@lookup("batter with the most sixes")
def most_sixes(s):
    return most_hits(s, "sixes")


@lookup("batter with the most fours")
def most_fours(s):
    return most_hits(s, "fours")


def most_hits(s, kind):
    everyone = {name: bat[kind] for card in s.cards for name, bat in card.batters.items()}
    high = max(everyone.values(), default=0)
    return f"Most {kind}: {' and '.join(name for name, hits in everyone.items() if hits == high)}, with {high}." if high else f"No {kind} yet."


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
    return (f"{striker} ({s.card.team}) is on strike with {batter_text(s.batting(striker)[0])}. "
            f"{other} is at the other end with {batter_text(s.batting(other)[0])}.")


@lookup("the partnership between the two current batters")
def partnership(s):
    if s.state["complete"]:
        return "The innings has just ended, so there is no partnership now."
    return f"{' and '.join(s.crease())} have added {stand_text(stands(s.card)[-1])}."


@lookup("the biggest partnership of the match")
def best_partnership(s):
    best, card = max(((stand, card) for card in s.cards for stand in stands(card)), key=lambda item: item[0]["runs"])
    if not best["runs"]:
        return "There is no partnership with a run yet."
    return f"The biggest partnership of this match: {' and '.join(best['pair'])} ({card.team}), {stand_text(best)}."


def stand_text(stand):
    return f"{many(stand['runs'], 'run')} off {many(stand['balls'], 'ball')}"


@lookup("who is bowling now, or who bowled last")
def current_bowler(s):
    return bowler(s, s.card.balls[-1]["bowler"]) if s.card.balls else None


@lookup("what happened on the last ball")
def last_ball(s):
    if not s.balls:
        return None
    ball = s.balls[-1]
    return f"Ball {ball['over']}.{ball['ball']}: {ball['commentary']}"


@lookup("the last four and the last six: who hit them, and when")
def last_boundary(s):
    found = []
    for runs, word in ((4, "four"), (6, "six")):
        if ball := next((ball for ball in reversed(s.balls) if ball["bat_runs"] == runs), None):
            found.append(f"The last {word} was by {ball['batter']} off {ball['bowler']}, in over {ball['over'] + 1}.")
    return " ".join(found) or "No boundary has been hit yet."


@lookup("batters who are out without a run, a duck")
def ducks(s):
    names = [name for card in s.cards for name, bat in card.batters.items() if bat["out"] and not bat["runs"]]
    return f"Out without a run: {' and '.join(names)}." if names else "Nobody is out without a run in this match."


@lookup("the last wicket, who got out most recently")
def last_wicket(s):
    ball = next((ball for ball in reversed(s.balls) if ball["wicket"]), None)
    if not ball:
        return "No wicket has fallen yet."
    runs = ball["scoreboard"]["batters"][ball["batter"]]["runs"]
    return f"{ball['batter']} was the last to go, {how_out_text(ball)} for {runs}, in over {ball['over'] + 1}."


@lookup("the last finished over and the one being bowled now")
def last_over(s):
    if not s.card.overs:
        return "No over has been bowled in this innings yet."
    now = max(s.card.overs)
    before = over_line(s, now - 1) + " " if now and "to come" in over_line(s, now) else ""
    return before + over_line(s, now)


@lookup("runs and wickets in the last few overs together; give how many overs as over", needs="over")
def last_overs(s, over):
    numbers = sorted(s.card.overs)[-over:]
    if not numbers:
        return None
    runs, wickets = (sum(s.card.overs[number][key] for number in numbers) for key in ("runs", "wickets"))
    when = f"Over {numbers[0] + 1}" if len(numbers) == 1 else f"Overs {numbers[0] + 1} to {numbers[-1] + 1}"
    return f"{when} of this innings brought {many(runs, 'run')} and {many(wickets, 'wicket')}."


@lookup("one over of this innings and the score after it, by over number from 1 to 20", needs="over")
def one_over(s, over):
    if over - 1 not in s.card.overs:
        return f"Over {over} has not been bowled in this innings."
    board = s.card.overs[over - 1]["board"]
    return f"{over_line(s, over - 1)} {s.card.team} were {board['runs']}/{board['wickets']} after {board['overs']} overs."


def over_line(s, number):
    over = s.card.overs[number]
    wickets = f" and {many(over['wickets'], 'wicket')}" if over["wickets"] else ", no wicket"
    to_come = f", with {many(6 - over['balls'], 'ball')} to come" if over["balls"] < 6 and not s.now["complete"] else ""
    return f"Over {number + 1}, bowled by {over['bowler']}: {many(over['runs'], 'run')}{wickets}{to_come}."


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
    return (f"{line['batting_team']} were {line['runs']}/{line['wickets']} after {line['overs']} overs of the powerplay, "
            f"{line['run_rate']} an over.")


@lookup("the first innings: its score, wickets, fours and sixes, and who batted first")
def first_innings(s):
    return ("The first innings is still being played. " if s.state["innings"] == 1 else "") + team_score(s, s.cards[0].team)


@lookup("which teams are playing, who is batting")
def teams(s):
    return f"{s.now['batting_team']} are batting against {s.now['bowling_team']}. This is innings {s.state['innings']}."


@lookup("who won, the result of this match or the previous one")
def result(s):
    if finished(s):
        return f"{finished(s)}."
    before = f" The previous match: {last_result(s)}." if last_result(s) else ""
    return "This match is still being played." + before


@lookup("greetings, and what can be asked here")
def what_to_ask(s):
    return "Ask about the score, the chase, any batter, bowler or over, partnerships, boundaries, extras or the last wicket."
