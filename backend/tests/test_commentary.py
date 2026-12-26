"""The AI's commentary: nothing invented, nothing late, and always a plan B."""
import asyncio
import json
import random
import tempfile
import time
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import commentary
from app.commentary import ENOUGH, FULL, KINDS, STANDARD, Commentary, fits, kind_of
from app.config import Settings
from app.cricket import TEAMS, initial_state, sample_delivery, transition
from app.main import create_app
from app.store import append_ball
from tests.fake_ai import FakeAI

GOOD_FOURS = ["{batter} cracks {bowler} through {zone} for four!", "Crisp and clean, {batter} sends {bowler} away for four.",
              "{bowler} bowls, {batter} smacks it past {zone} to the boundary!"]


def a_ball(**delivery):
    return transition(initial_state(), **delivery)[1]


class CheckTests(unittest.TestCase):
    def test_our_own_lines_pass_and_every_kind_has_one_without_a_place(self):
        for kind, lines in STANDARD.items():
            self.assertEqual([line for line in lines if not fits(line, kind)], [])
            self.assertTrue(any("{zone}" not in line for line in lines) or kind == "caught", kind)

    def test_lively_lines_are_accepted(self):
        for kind, line in (
            ("dot", "{bowler} keeps it tight, and {batter} plays it back to {zone} for no run."),
            ("one", "Soft hands from {batter}, a quick single off {bowler} to {zone}."),
            ("two", "{batter} places {bowler} past {zone} and they hustle back for two."),
            ("three", "{batter} steers {bowler} past {zone} and they run hard for three."),
            ("four", "What a shot! {batter} cracks {bowler} through {zone}, four all the way."),
            ("six", "{batter} blasts {bowler} over {zone}, and it sails away for six!"),
            ("caught", "Gone! {batter} lifts it to {zone}, a safe catch, and {bowler} has the wicket."),
            ("bowled", "{bowler} steams in and knocks the stumps back, {batter} is gone!"),
            ("wide", "{bowler} sends it down wide, and {batter} lets it go for an extra run."),
            ("no_ball", "{bowler} gives away a no-ball, and {batter} collects an extra run."),
        ):
            self.assertTrue(fits(line, kind), line)

    def test_anything_the_ball_data_does_not_say_is_refused(self):
        for reason, kind, line in (
            ("a milestone", "four", "{batter} reaches fifty with a four off {bowler}!"),
            ("a number", "four", "{batter} hits {bowler} for 4, his 3rd boundary!"),
            ("another ball", "four", "Another four! {batter} takes on {bowler} again."),
            ("the match", "four", "{batter} wins it for the team, four off {bowler}!"),
            ("a delivery", "dot", "{bowler} lands a yorker and {batter} gets no run."),
            ("a shot", "four", "{batter} pulls {bowler} to {zone} for four."),
            ("the crowd", "six", "The crowd loves it, {batter} hits {bowler} for six!"),
            ("a real name", "four", "Virat sends it for four, {batter} off {bowler}."),
            ("the wrong result", "four", "{batter} launches {bowler} over {zone} for six!"),
            ("no result", "four", "{batter} meets {bowler} with a lovely shot."),
            ("two results", "one", "{batter} takes a single off {bowler}, no, that is four!"),
            ("a wicket that never fell", "dot", "{batter} is out, no run off {bowler}."),
            ("swapped roles", "four", "{bowler} hits {batter} through {zone} for four!"),
            ("swapped roles", "dot", "{batter} runs in to {bowler}, no run."),
            ("the bowler is out", "bowled", "Bowled! {bowler} is gone, great work by {batter}."),
            ("a place for a wide", "wide", "{bowler} sends it wide of {batter} to {zone}."),
            ("a place without a direction", "four", "{batter} hits {bowler} for four, {zone}!"),
            ("clumsy with long-off", "four", "{batter} hits it to {zone} off {bowler} for four."),
            ("a missing name", "four", "{batter} finds the boundary with a lovely shot."),
            ("a name twice", "four", "{batter} hits {bowler} for four, great shot by {batter}."),
            ("an unknown blank", "four", "{batter} hits {bowler} for four past {umpire}."),
            ("code", "four", "{batter.__class__} hits {bowler} for four."),
            ("a second line", "four", "{batter} hits {bowler} for four.\nGreat shot."),
            ("another language", "four", "{batter} ne {bowler} ko four maara, kya shot hai!"),
            ("not text", "four", ["{batter} hits {bowler} for four."]),
            ("far too long", "four", "{batter} hits {bowler} for four, " + "and it goes " * 12),
        ):
            with self.subTest(reason):
                self.assertFalse(fits(line, kind))

    def test_every_ball_of_a_long_match_is_described(self):
        random.seed(8)
        state, writer, seen = initial_state(), Commentary(), set()
        for _ in range(1500):
            state, ball = transition(state, **sample_delivery())
            text = writer.describe(ball)["commentary"]
            seen.add(kind_of(ball))
            self.assertIn(ball["batter"], text)
            self.assertIn(ball["bowler"], text)
            self.assertNotRegex(text, r"[{}]|None")
        self.assertEqual(seen, set(KINDS))

    def test_a_no_ball_with_runs_says_both(self):
        text = Commentary().describe(a_ball(extra="no_ball", bat_runs=4))["commentary"]
        self.assertEqual(text, "No-ball by Om Saxena, and Arjun Rao hits it for 4.")


class AiLinesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ai = FakeAI({"lines": GOOD_FOURS + ["{batter} reaches his century with a four off {bowler}!", 7, None]})
        self.settings = Settings(sqlite_path=folder.name + "/db", groq_key="fixture", simulator_enabled=False)
        self.app = create_app(self.settings, moderation_transport=httpx.MockTransport(self.ai))
        self.api = self.enterContext(TestClient(self.app))
        self.writer = self.app.state.commentary

    def bowl(self, **delivery):
        return append_ball(self.app.state.db, delivery=delivery, describe=self.app.state.hub.describe)

    def test_the_ai_line_is_part_of_the_stored_ball(self):
        self.assertEqual(self.api.portal.call(self.writer.write_more, "four"), 3)  # the one about a century is refused
        ball = self.bowl(bat_runs=4, zone="extra cover")
        self.assertEqual(ball["commentary_source"], "groq_template")
        self.assertIn("Arjun Rao", ball["commentary"])
        self.assertEqual(self.api.get("/api/matches/demo/balls?since=0").json()["balls"], [ball])
        self.assertEqual(self.bowl(bat_runs=1)["commentary_source"], "fallback")  # no AI line for a single yet

    def test_the_ai_never_sees_a_name_or_a_score(self):
        self.bowl(bat_runs=6)
        self.api.portal.call(self.writer.write_more, "six")
        sent = json.dumps(self.ai.calls)
        for word in ("Arjun", "Saxena", "Mumbai", "6/0"):
            self.assertNotIn(word, sent)

    def test_lines_survive_a_restart_and_a_stricter_check_removes_old_ones(self):
        self.api.portal.call(self.writer.write_more, "four")
        self.writer.save("four", ["{batter} reaches a hundred with a four off {bowler}."])  # from an older, laxer version
        calls = len(self.ai.calls)
        restarted = Commentary(self.app.state.db)
        restarted.load()
        self.assertEqual(sorted(restarted.written["four"]), sorted(GOOD_FOURS))
        self.assertEqual(restarted.describe(a_ball(bat_runs=4, zone="point"))["commentary_source"], "groq_template")
        self.assertEqual(len(self.ai.calls), calls)

    def test_every_line_is_used_before_one_comes_back(self):
        self.api.portal.call(self.writer.write_more, "four")
        texts = [self.writer.describe(a_ball(bat_runs=4, zone="point"))["commentary"] for _ in range(6)]
        self.assertEqual((len(set(texts[:3])), texts[:3]), (3, texts[3:]))
        # A ball without a place skips the lines that need one.
        self.assertEqual({self.writer.describe(a_ball(bat_runs=4))["commentary"] for _ in range(3)},
                         {"Crisp and clean, Arjun Rao sends Om Saxena away for four."})

    def test_a_dead_or_confused_ai_changes_nothing(self):
        for reply in (httpx.ReadTimeout("slow"), httpx.Response(500), {"lines": "four"}, {"lines": {}}, {"text": "hi"}, [1], None):
            self.ai.reply = reply if reply is not None else httpx.Response(200, text="not json")
            self.assertEqual(self.api.portal.call(self.writer.write_more, "four"), 0)
        started = time.monotonic()
        for _ in range(20):
            self.assertEqual(self.bowl(bat_runs=4)["commentary_source"], "fallback")
        self.assertLess(time.monotonic() - started, 2)


class KeepWritingTests(unittest.IsolatedAsyncioTestCase):
    async def run_until_done(self, lines_per_call, rounds=2000):
        """Runs the background job with a clock that never really waits. Returns (AI calls, the waits)."""
        writer, waits, calls = Commentary(), [], []

        async def write_more(kind):
            calls.append(kind)
            writer.written[kind].extend(f"{kind} {len(calls)} {n}" for n in range(lines_per_call))
            return lines_per_call

        async def sleep(seconds):
            waits.append(seconds)
            if len(waits) >= rounds:
                raise asyncio.CancelledError
        writer.write_more = write_more
        with patch.object(commentary.asyncio, "sleep", sleep):
            try:
                await writer.keep_writing()
            except asyncio.CancelledError:
                pass
        return writer, calls, waits

    async def test_it_hurries_at_first_then_slows_down_then_stops(self):
        writer, calls, waits = await self.run_until_done(5)
        self.assertTrue(all(len(lines) == FULL for lines in writer.written.values()))
        self.assertEqual(calls[:len(KINDS)], list(KINDS))              # one call for every kind first
        self.assertEqual(waits, [commentary.SOON] * 20 + [commentary.LATER] * 40)
        self.assertGreaterEqual(5 * 2, ENOUGH)

    async def test_a_dead_ai_is_asked_once_an_hour(self):
        _, calls, waits = await self.run_until_done(0, rounds=30)
        self.assertEqual((len(calls), waits), (30, [commentary.SOON] * 2 + [commentary.PAUSE] * 28))


if __name__ == "__main__":
    unittest.main()
