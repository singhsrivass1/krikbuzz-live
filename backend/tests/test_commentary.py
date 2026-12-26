"""The AI's commentary: nothing invented, nothing late, and good lines from the first ball on."""
import random
import tempfile
import time
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import commentary
from app.commentary import KINDS, PICKED, PLENTY, WRITER, Commentary, blank, example, fill, fits, kind_of, moment
from app.config import Settings
from app.cricket import CATCHES, TEAMS, ZONES, initial_state, sample_delivery, transition
from app.main import create_app
from app.store import append_ball
from tests.fake_ai import FakeAI


def a_ball(state=None, **delivery):
    return transition(state or initial_state(), **delivery)[1]


class CheckTests(unittest.TestCase):
    def test_the_picked_lines_are_complete(self):
        self.assertEqual(set(PICKED), set(KINDS))
        for kind, lines in PICKED.items():
            self.assertEqual([line for line in lines if not fits(line, kind)], [])
            self.assertEqual(len(lines), len(set(lines)))
            if kind != "caught":  # a ball can come without a place, but a catch never does
                self.assertTrue(any("{place}" not in line for line in lines), kind)

    def test_new_mixtures_of_the_picked_words_are_accepted(self):
        for kind, line in (
            ("four", "Four! {batter} beats the field at {place}, four runs off {bowler}."),
            ("one", "{batter} works {bowler} to {place} for a single."),
        ):
            self.assertTrue(fits(line, kind), line)

    def test_anything_the_ball_data_does_not_say_is_refused(self):
        for reason, kind, line in (
            ("a milestone", "four", "{batter} reaches fifty with a four off {bowler}!"),
            ("a number", "four", "{batter} hits {bowler} for 4, his 3rd boundary!"),
            ("another ball", "four", "Another four! {batter} takes on {bowler} again."),
            ("the match", "four", "{batter} wins it for the team, four off {bowler}!"),
            ("a delivery", "dot", "{bowler} lands a yorker and {batter} gets no run."),
            ("a shot", "four", "{batter} pulls {bowler} to {place} for four."),
            ("the crowd", "six", "The crowd loves it, {batter} hits {bowler} for six!"),
            ("a real name", "four", "Virat sends it for four, {batter} off {bowler}."),
            ("the wrong result", "four", "{batter} sends {bowler} over {place} for six!"),
            ("no result", "four", "{batter} beats the field at {place} off {bowler}."),
            ("two results", "one", "{batter} takes a single off {bowler}, no, that is four!"),
            ("a wicket that never fell", "dot", "{batter} is out, no run off {bowler}."),
            ("swapped names", "four", "{bowler} beats the field at {place}, four runs off {batter}."),
            ("swapped names", "bowled", "The bails are off! {batter} has bowled {bowler}."),
            ("a place for a wide", "wide", "{bowler} sends it wide of {batter} to {place}."),
            ("clumsy next to the place", "four", "{batter} hits it to {place} off {bowler} for four."),
            ("a missing name", "four", "{batter} finds the boundary with a lovely shot."),
            ("a name twice", "four", "{batter} beats the field at {place}, four runs for {batter}."),
            ("an unknown blank", "four", "{batter} hits {bowler} for four past {umpire}."),
            ("code", "four", "{batter.__class__} hits {bowler} for four."),
            ("a loose bracket", "four", "{batter}} beats the field at {place}, four runs off {bowler}."),
            ("a second line", "four", "{batter} beats the field at {place}, four\nruns off {bowler}."),
            ("another language", "four", "{batter} ne {bowler} ko four maara, kya shot hai!"),
            ("far too long", "four", "{batter} beats the field at {place}, four runs off {bowler}" + ", four runs" * 9),
            # These came from a real model, and were on the live site for a day.
            ("clumsy", "dot", "Dot ball, {bowler} gives {batter} nothing over."),
            ("clumsy", "one", "{batter} launches a single to {place} as {bowler} steams."),
            ("clumsy", "two", "{batter} hits to {place} and {bowler} bowls, couple runs reach."),
        ):
            with self.subTest(reason, line=line):
                self.assertFalse(fits(line, kind))

    def test_names_and_places_become_blanks(self):
        ball = {"batter": "Dev Shah", "bowler": "Ved Singh", "place": "mid-wicket"}
        self.assertEqual(blank("Mid\u2011wicket is where Dev Shah finds the gap, four off Ved Singh.", ball),
                         "{place} is where {batter} finds the gap, four off {bowler}.")
        self.assertEqual(fill("That's four! {place} is where {batter} beats {bowler}.", "Dev Shah", "Ved Singh", "mid-wicket"),
                         "That's four! Mid-wicket is where Dev Shah beats Ved Singh.")
        self.assertEqual(blank(None, ball), "None")

    def test_every_ball_of_a_long_match_is_described(self):
        random.seed(8)
        state, writer, seen = initial_state(), Commentary(), set()
        for _ in range(3000):
            state, ball = transition(state, **sample_delivery())
            text = writer.describe(ball)["commentary"]
            seen.add(kind_of(ball))
            self.assertIn(ball["batter"], text)
            self.assertIn(ball["bowler"], text)
            self.assertNotRegex(text, r"[{}]|None|  |-off off")
            self.assertRegex(text, r"^[A-Z].*[.!]$")
        self.assertEqual(seen, set(KINDS))

    def test_a_no_ball_with_runs_says_both(self):
        text = Commentary().describe(a_ball(extra="no_ball", bat_runs=4))["commentary"]
        self.assertEqual(text, "No-ball by Om Saxena, and Arjun Rao hits it for 4.")

    def test_the_examples_for_the_ai_can_happen(self):
        for kind in KINDS:
            for _ in range(30):
                ball = example(kind)
                batting = next(names for names in TEAMS.values() if ball["batter"] in names)
                self.assertNotIn(ball["bowler"], batting)
                if "place" in ball:
                    self.assertIn(ball["place"], [*CATCHES, *(place for places in ZONES.values() for place in places)])


class MomentTests(unittest.TestCase):
    def test_what_makes_a_ball_special(self):
        state = initial_state()
        state["batters"]["Arjun Rao"] = {"runs": 47, "balls": 30}
        state.update(runs=96, legal_balls=60)
        chase = initial_state(1, 2, 120)
        chase.update(runs=110, legal_balls=114, wickets=9)
        for expected, before, delivery in (
            ("", initial_state(), {"bat_runs": 4}),
            ("That's 50 for Rao, off 31 balls!", state, {"bat_runs": 3}),
            ("That's 50 for Rao, off 31 balls!", state, {"bat_runs": 6}),
            ("", state, {"bat_runs": 2}),
            ("That's 100 up for Mumbai Meteors.", state | {"runs": 98}, {"bat_runs": 2}),
            ("That's 100 up for Mumbai Meteors.", state | {"runs": 99}, {"extra": "wide"}),
            ("Rao made 47 off 31.", state, {"wicket": True}),
            ("A duck for Rao.", initial_state(), {"wicket": True}),
            ("Mumbai Meteors finish on 97/0.", state | {"legal_balls": 119}, {"bat_runs": 1}),
            ("Mumbai Meteors are all out for 96.", state | {"wickets": 9}, {"wicket": True}),
            ("Delhi Falcons need 7 off 5.", chase, {"bat_runs": 4}),
            ("Delhi Falcons need 10 off 6.", chase, {"extra": "wide"}),
            ("Mumbai Meteors won by 10 runs!", chase, {"wicket": True}),
            ("Delhi Falcons won by 1 wicket!", chase | {"runs": 118}, {"bat_runs": 6}),
        ):
            with self.subTest(expected):
                self.assertEqual(moment(a_ball(before, **delivery)), expected)

    def test_it_follows_the_line_of_the_ai(self):
        state = initial_state()
        state["batters"]["Arjun Rao"] = {"runs": 48, "balls": 30}
        found = Commentary().describe(a_ball(state, bat_runs=4, zone="point"))
        self.assertRegex(found["commentary"], r"^.*(?:[Ff]our|boundary).*[.!] That's 50 for Rao, off 31 balls!$")
        self.assertEqual(found["moment"], "That's 50 for Rao, off 31 balls!")
        self.assertNotIn("moment", Commentary().describe(a_ball(bat_runs=4)))


def write_lines(system, facts):
    """An AI that writes two kinds of lines: one that is fine, and one with a milestone that it made up."""
    lines = []
    for number, ball in enumerate(facts["balls"]):
        kind = next(kind for kind, (result, _, _) in KINDS.items() if result == ball["result"])
        known = next(line for line in PICKED[kind] if ("{place}" in line) == ("place" in ball))
        text = fill(known, ball["batter"], ball["bowler"], ball.get("place")).rstrip(".!") + "!!!"  # differs from the picked line
        lines.append(text if number % 2 else text + " That's his fifty.")
    return {"lines": lines}


class AiLinesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ai = FakeAI(write_lines)
        self.settings = Settings(sqlite_path=folder.name + "/db", groq_key="fixture", simulator_enabled=False)
        self.app = create_app(self.settings, ai_transport=httpx.MockTransport(self.ai))
        self.api = self.enterContext(TestClient(self.app))
        self.writer = self.app.state.commentary

    def bowl(self, **delivery):
        return append_ball(self.app.state.db, delivery=delivery, describe=self.app.state.hub.describe)

    def test_new_lines_are_checked_stored_and_used(self):
        found = self.api.portal.call(self.writer.write_more)
        self.assertTrue(0 < len(found) <= 7)  # the other seven had a made-up fifty
        with self.app.state.db.transaction() as conn:
            self.assertEqual({(row["kind"], row["line"]) for row in conn.execute("SELECT kind,line FROM phrases")}, set(found))
        delivery = {"dot": {}, "one": {"bat_runs": 1}, "two": {"bat_runs": 2}, "three": {"bat_runs": 3}, "four": {"bat_runs": 4},
                    "six": {"bat_runs": 6}, "caught": {"wicket": True}, "bowled": {"wicket": True},
                    "wide": {"extra": "wide"}, "no_ball": {"extra": "no_ball"}}
        for kind, line in found:
            ball = a_ball(**delivery[kind], zone="point" if KINDS[kind][2] else None)
            described = [self.writer.describe(ball) for _ in range(len(self.writer.lines[kind]))]
            expected = fill(line, "Arjun Rao", "Om Saxena", "point")
            self.assertTrue(any(item["commentary"].startswith(expected) for item in described), expected)

    def test_the_line_is_part_of_the_stored_ball(self):
        ball = self.bowl(bat_runs=4, zone="extra cover")
        self.assertEqual(ball["commentary_source"], "groq_template")
        self.assertIn("Arjun Rao", ball["commentary"])
        self.assertEqual(self.api.get("/api/matches/demo/balls?since=0").json()["balls"], [ball])

    def test_the_ai_sees_example_balls_only(self):
        self.api.portal.call(self.writer.write_more)
        call = self.ai.calls[0]
        self.assertEqual(call["model"], WRITER)
        self.assertEqual(len(call["facts"]["balls"]), 14)
        self.assertEqual(len(call["facts"]["examples"]), len(KINDS))
        for ball in call["facts"]["balls"]:
            self.assertLessEqual(set(ball), {"batter", "bowler", "result", "place"})  # no score, no over, nothing to repeat

    def test_lines_survive_a_restart_and_a_stricter_check_removes_old_ones(self):
        found = self.api.portal.call(self.writer.write_more)
        self.writer.save([("four", "{batter} reaches a hundred with a four off {bowler}."), ("old_kind", "x"), ("four", PICKED["four"][0])])
        calls, restarted = len(self.ai.calls), Commentary(self.app.state.db)
        restarted.load()
        for kind, lines in restarted.lines.items():
            self.assertEqual(sorted(lines), sorted([*PICKED[kind], *(line for of, line in found if of == kind)]))
        with self.app.state.db.transaction() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) AS n FROM phrases").fetchone()["n"], len(found))
        self.assertEqual(len(self.ai.calls), calls)

    def test_every_line_is_used_before_one_comes_back(self):
        count = len(PICKED["four"])
        texts = [self.writer.describe(a_ball(bat_runs=4, zone="point"))["commentary"] for _ in range(2 * count)]
        self.assertEqual((len(set(texts)), texts[:count]), (count, texts[count:]))
        for _ in range(count):  # a ball without a place skips the lines that need one
            self.assertNotIn("None", self.writer.describe(a_ball(bat_runs=4))["commentary"])

    def test_a_dead_or_confused_ai_changes_nothing(self):
        for reply in (httpx.ReadTimeout("slow"), httpx.Response(500), {"lines": "four"}, {"lines": {}}, {"text": "hi"}, [1],
                      {"lines": [None, 7, {}, ["x"]]}, httpx.Response(200, text="not json")):
            self.app.state.ai.resting.clear()
            self.ai.reply = reply
            self.assertEqual(self.api.portal.call(self.writer.write_more), [])
        started = time.monotonic()
        for _ in range(20):
            ball = self.bowl(bat_runs=4)
            self.assertIn(ball["bowler"], ball["commentary"])
        self.assertLess(time.monotonic() - started, 2)


class KeepWritingTests(unittest.IsolatedAsyncioTestCase):
    async def test_it_writes_every_half_hour_until_there_is_plenty_and_survives_errors(self):
        writer, waits, calls = Commentary(), [], []

        async def write_more():
            calls.append(1)
            if len(calls) == 2:
                raise OSError("the database is away")
            writer.lines["dot"].extend(f"{len(calls)} {n}" for n in range(8))

        async def sleep(seconds):
            waits.append(seconds)
        with patch.object(writer, "write_more", write_more), patch.object(commentary.asyncio, "sleep", sleep), self.assertLogs():
            await writer.keep_writing()
        self.assertGreaterEqual(sum(map(len, writer.lines.values())), PLENTY)
        self.assertEqual(set(waits), {commentary.EVERY})

    async def test_most_new_lines_are_for_the_balls_that_repeat_most(self):
        class Listener:
            async def ask(self, instruction, data, **options):
                asked.extend(ball["result"] for ball in data["balls"])
        asked, writer = [], Commentary(ai=Listener())
        random.seed(4)
        for _ in range(100):
            await writer.write_more()
        count = {result: asked.count(result) for result in set(asked)}
        self.assertGreater(count["no run"], 3 * count["SIX"])
        self.assertGreater(count["1 run"], 3 * count["wide"])
        self.assertEqual(len(count), len(KINDS))  # but every kind gets some


if __name__ == "__main__":
    unittest.main()
