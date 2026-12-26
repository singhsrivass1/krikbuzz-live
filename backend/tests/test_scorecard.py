"""The full scorecard for the page, and what each ball adds to it."""
import json
import random
import tempfile
import unittest

from fastapi.testclient import TestClient

from app.config import Settings
from app.cricket import CATCHES, TEAMS, ZONES, initial_state, sample_delivery, transition
from app.main import create_app
from app.store import append_ball


class ScorecardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app(Settings(sqlite_path=folder.name + "/db", simulator_enabled=False))
        self.api = self.enterContext(TestClient(self.app))

    def card(self):
        return self.api.get("/api/matches/demo/scorecard").json()

    def bowl(self, *deliveries):
        return [append_ball(self.app.state.db, delivery=delivery) for delivery in deliveries][-1]

    def test_before_and_after_the_first_balls(self):
        first = self.card()["scorecards"][0]
        self.assertEqual([(bat["name"], bat["runs"]) for bat in first["batters"]], [("Arjun Rao", 0), ("Dev Shah", 0)])
        self.bowl({"bat_runs": 4}, {"extra": "wide"}, {"wicket": True, "zone": "point"}, {"bat_runs": 1})
        info = self.card()
        card = info["scorecards"][0]
        self.assertEqual((info["seq"], card["runs"], card["wickets"], card["overs"], card["extras"]), (4, 6, 1, "0.3", 1))
        self.assertEqual([(bat["name"], bat["runs"], bat["balls"], bat["out"]) for bat in card["batters"]],
                         [("Arjun Rao", 4, 2, "caught at point off Om Saxena"), ("Dev Shah", 0, 0, None), ("Kabir Mehta", 1, 1, None)])
        self.assertEqual(card["bowlers"], [{"name": "Om Saxena", "runs": 6, "balls": 3, "wickets": 1}])
        self.assertEqual((card["striker"], card["partnership"], card["over_by_over"]), ("Dev Shah", {"runs": 1, "balls": 1}, [[6, 1]]))
        self.assertEqual(self.api.get("/api/matches/nope/scorecard").status_code, 404)

    def test_an_old_wicket_without_details_is_only_called_out(self):
        ball = self.bowl({"wicket": True})
        self.assertEqual(ball["how_out"], "bowled by Om Saxena")
        with self.app.state.db.transaction(write=True) as conn:  # as it was stored before 26 December
            conn.execute("UPDATE balls SET payload=?", (json.dumps({key: ball[key] for key in ball if key != "how_out"}),))
        self.assertEqual(self.card()["scorecards"][0]["batters"][0]["out"], "out to Om Saxena")

    def test_result_and_the_next_match(self):
        self.bowl(*[{"wicket": True}] * 10)
        last = self.bowl({"bat_runs": 6})
        self.assertEqual((last["result"], self.card()["result"]), ("Delhi Falcons won by 10 wickets",) * 2)
        # Nobody bowled a ball to Ishaan Roy, but he was there at the end: not out, in his place in the batting order.
        first = self.card()["scorecards"][0]["batters"]
        self.assertEqual([bat["name"] for bat in first], TEAMS["Mumbai Meteors"])
        self.assertEqual([(bat["name"], bat["balls"]) for bat in first if not bat["out"]], [("Ishaan Roy", 0)])
        self.bowl({})
        info = self.card()
        self.assertEqual((info["cycle"], info["result"], info["last_result"]), (2, None, "Delhi Falcons won by 10 wickets"))

    def test_my_predictions(self):
        token = self.api.post("/api/auth/signup", json={"email": "f@example.test", "password": "test-password", "name": "Fan"}).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        self.api.post("/api/matches/demo/predictions", json={"innings": 1, "over": 0, "bucket": "6-10"}, headers=headers)
        self.bowl(*[{"bat_runs": 1}] * 6)
        self.assertEqual(self.api.get("/api/matches/demo/predictions", headers=headers).json()["predictions"],
                         [{"cycle": 1, "innings": 1, "over": 0, "bucket": "6-10", "points": 10, "void": False}])
        self.assertEqual(self.api.get("/api/matches/demo/predictions").status_code, 401)

    def test_rude_names_are_refused(self):
        body = {"email": "g@example.test", "password": "test-password", "name": "f.u.c.k"}
        self.assertEqual(self.api.post("/api/auth/signup", json=body).status_code, 422)


class BallTests(unittest.TestCase):
    def test_crease_and_shot_direction(self):
        random.seed(5)
        state = initial_state()
        for _ in range(2000):
            delivery = sample_delivery()
            state, ball = transition(state, **delivery)
            names = list(state["batters"])
            self.assertEqual(ball["crease"], [names[state["striker"]], names[state["non_striker"]]])
            if ball["extra"]:
                self.assertNotIn("zone", ball)
            elif ball["wicket"]:
                self.assertIn(ball.get("zone"), CATCHES)
            else:
                self.assertIn(ball["zone"], ZONES[ball["bat_runs"]])
