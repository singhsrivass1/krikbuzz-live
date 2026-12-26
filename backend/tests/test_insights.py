"""The AI connection and the innings highlights. Whatever the AI answers, no number is ever invented."""
import asyncio
import json
import tempfile
import time
import unittest
from dataclasses import replace

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.insights import NOT_UNDERSTOOD, REFUSAL, Insights
from app.main import create_app
from app.store import append_ball
from tests.fake_ai import FakeAI, says

ODD_QUESTION = "Which batter should I be most excited about?"


class AppTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ai = FakeAI({"lookups": []})
        self.settings = Settings(sqlite_path=folder.name + "/db", groq_key="fixture", simulator_enabled=False)
        self.app = create_app(self.settings, moderation_transport=httpx.MockTransport(self.ai))
        self.api = self.enterContext(TestClient(self.app))
        self.db = self.app.state.db

    def ask(self, question):
        return self.api.post("/api/matches/demo/ask", json={"question": question}).json()

    def bowl(self, *deliveries):
        return [append_ball(self.db, delivery=delivery) for delivery in deliveries]


class AskTests(AppTest):
    def test_easy_questions_cost_no_ai_call_and_follow_the_match(self):
        self.assertEqual(self.ask("Who is the top scorer?")["answer"], "Nobody has scored yet.")
        self.bowl({"bat_runs": 1}, {"bat_runs": 1}, {"extra": "wide"})
        self.assertEqual(self.ask("Who's the top scorer?"), {
            "answer": "Top scorer of this match: Arjun Rao (Mumbai Meteors) with 1* off 1 ball and Dev Shah (Mumbai Meteors) with 1* off 1 ball.",
            "seq": 3, "source": "rules", "lookups": ["top_scorer"]})
        self.assertEqual(self.ask("What is the score?")["answer"],
                         "Mumbai Meteors are 3/0 after 0.2 overs against Delhi Falcons.")
        self.assertEqual(self.ask("Run rate")["answer"], "Mumbai Meteors are scoring at 9.0 runs an over.")
        self.assertEqual(self.ai.calls, [])

    def test_the_top_scorer_of_the_match_and_of_the_innings(self):
        self.bowl({"bat_runs": 6}, *[{"wicket": True}] * 10)
        self.assertIn("Arjun Rao (Mumbai Meteors) with 6", self.ask("top scorer")["answer"])
        self.bowl({"bat_runs": 4})
        self.assertEqual(self.ask("top scorer")["answer"],
                         "Top scorer of this match: Arjun Rao (Mumbai Meteors) with 6 off 2 balls (0 fours, 1 six). "
                         "In this innings: Aditya Malik (Delhi Falcons) with 4* off 1 ball (1 four, 0 sixes).")

    def test_a_popular_question_costs_one_ai_call(self):
        self.ai.reply = {"lookups": [{"name": "top_scorer"}]}
        self.bowl({"bat_runs": 4})
        for text in (ODD_QUESTION, "  which batter SHOULD i be most excited  about?"):
            self.assertIn("with 4* off 1 ball", self.ask(text)["answer"])
        self.bowl({"bat_runs": 6})
        reply = self.ask(ODD_QUESTION)  # understood before, answered with the newest numbers
        self.assertIn("with 10* off 2 balls", reply["answer"])
        self.assertEqual((reply["source"], len(self.ai.calls)), ("groq", 1))

    def test_a_crowd_with_the_same_question_shares_one_ai_call(self):
        self.ai.reply = {"lookups": [{"name": "top_scorer"}]}
        self.bowl({"bat_runs": 4})

        async def crowd():
            return await asyncio.gather(*(self.app.state.editor.ask("demo", ODD_QUESTION) for _ in range(50)))
        replies = self.api.portal.call(crowd)
        self.assertEqual({reply["answer"] for reply in replies},
                         {"Top scorer of this match: Arjun Rao (Mumbai Meteors) with 4* off 1 ball (1 four, 0 sixes)."})
        self.assertEqual(len(self.ai.calls), 1)

    def test_every_way_the_ai_can_fail(self):
        self.bowl({"bat_runs": 6})
        for reply in (httpx.Response(200, text="not json"), httpx.Response(200, json={"choices": []}), says({"lookups": []}, finish="length"),
                      httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": "[1]"}}]}),
                      httpx.ConnectError("offline"), httpx.ReadTimeout("slow"), httpx.Response(401), httpx.Response(500), httpx.Response(429)):
            self.ai.reply = reply
            data = self.ask(ODD_QUESTION)
            self.assertEqual((data["answer"], data["source"]), (NOT_UNDERSTOOD, "refusal"))
        calls = len(self.ai.calls)
        self.ask(ODD_QUESTION)
        self.assertEqual(len(self.ai.calls), calls)  # after "too many requests" it leaves the AI alone for a minute
        self.app.state.editor.retry_after = 0
        for made_up in ({"answer": "999 runs"}, {"lookups": "score"}, {"lookups": [{"name": "final_score"}]}):
            self.ai.reply = made_up
            self.app.state.editor.understood.clear()
            self.assertEqual(self.ask(ODD_QUESTION)["answer"], REFUSAL)

    def test_bad_requests(self):
        self.assertEqual(self.api.post("/api/matches/unknown/ask", json={"question": "score"}).status_code, 404)
        self.assertEqual(self.api.post("/api/matches/demo/ask", json={"question": "  "}).status_code, 422)


class HighlightsTests(AppTest):
    def innings(self):
        """A first innings of three overs with a bit of everything, all out."""
        return self.bowl(*[{"bat_runs": 4}] * 3, {"bat_runs": 6}, {"extra": "wide"}, {}, {}, *[{"wicket": True, "zone": "long-on"}] * 10)[-1]

    def test_the_facts_are_right(self):
        ball = self.innings()
        self.assertEqual(ball["highlights"], [
            "Mumbai Meteors made 19/10 in 2.4 overs.", "Delhi Falcons need 20 runs to win.",
            "Arjun Rao top-scored with 18 off 7 balls (3 fours, 1 six).",
            "Sahil Rana was the best bowler, with 6/0 in 1.0 overs.",
            "The biggest over was over 1, with 19 runs off Om Saxena.", "Mumbai Meteors hit 3 fours and 1 six."])
        self.assertEqual((ball["summary"], ball["summary_source"]), (ball["highlights"][:3], "fallback"))
        last = self.bowl({"bat_runs": 6}, {"bat_runs": 6}, {"bat_runs": 6}, {"bat_runs": 2})[-1]
        self.assertEqual(last["summary"], ["Delhi Falcons made 20/0 in 0.4 overs.", "Delhi Falcons won by 10 wickets.",
                                           "Aditya Malik top-scored with 20* off 4 balls (0 fours, 3 sixes)."])
        self.assertNotIn("highlights", self.bowl({})[0])

    def test_the_ai_picks_three_and_every_fan_gets_them(self):
        self.ai.reply = {"picks": [0, 3, 2]}
        ball = self.innings()
        with self.api.websocket_connect(f"/ws?matchId=demo&since={ball['seq']}") as fan:
            self.api.portal.call(self.app.state.hub.publish, ball)
            message = fan.receive_json()
        self.assertEqual(message, {"type": "summary", "matchId": "demo", "ball_seq": 17, "cycle": 1, "innings": 1,
                                   "summary": [ball["highlights"][n] for n in (0, 3, 2)], "summary_source": "groq_selection"})
        self.assertEqual(self.api.get("/api/matches/demo/summaries").json()["summaries"], [message])
        self.bowl({"bat_runs": 1})
        self.assertEqual(self.api.get("/api/matches/demo/scorecard").json()["summary"], message)

    def test_without_a_usable_choice_the_standard_three_stay(self):
        ball = self.innings()
        for reply in ({"picks": [1, 2, 3]}, {"picks": [0, 0, 1]}, {"picks": [0, 1]}, {"picks": [0, 1, 99]}, {"picks": [0, 1, True]},
                      {"picks": "012"}, {"summary": ["India won"]}, httpx.Response(500)):
            self.ai.reply = reply
            self.assertIsNone(self.api.portal.call(self.app.state.editor.sum_up, ball), reply)
        self.assertEqual(self.api.get("/api/matches/demo/summaries").json()["summaries"][0]["summary"], ball["summary"])

    def test_on_the_live_site_the_ai_chooses_once_an_hour(self):
        self.ai.reply = {"picks": [0, 4, 1]}
        ball = self.innings()

        async def three_innings():
            async with httpx.AsyncClient(transport=httpx.MockTransport(self.ai)) as client:
                editor = Insights(self.db, replace(self.settings, production=True), client, None, None)
                found = [await editor.sum_up(ball) for _ in range(3)]
                editor.next_order[(1, 6)] = time.monotonic() - 1
                return [*found, await editor.sum_up(ball)]
        found = self.api.portal.call(three_innings)
        self.assertEqual([item["summary_source"] for item in found],
                         ["groq_selection", "cached_order", "cached_order", "groq_selection"])
        self.assertEqual({json.dumps(item["summary"]) for item in found}, {json.dumps([ball["highlights"][n] for n in (0, 4, 1)])})
        self.assertEqual(len(self.ai.calls), 2)


if __name__ == "__main__":
    unittest.main()
