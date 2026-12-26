import json
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import Settings
from app.cricket import initial_state
from app.main import create_app
from app.predictions import Prediction, leaderboard, settle, submit, window
from app.store import append_ball, get_matches


class PredictionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = Settings(sqlite_path=folder.name + "/test.sqlite3", simulator_enabled=False)
        self.client = self.enterContext(TestClient(create_app(self.settings)))
        self.db = self.client.app.state.db
        with self.db.transaction(write=True) as c:
            for uid in "abc":
                c.execute("INSERT INTO users VALUES (?,?,?,?,?)", (uid,uid+"@test.org",uid,"unused","fan"))

    def test_all_buckets_and_boundaries(self):
        cases = [(0,[10,3,0]), (5,[10,3,0]), (6,[3,10,3]), (10,[3,10,3]), (11,[0,3,10])]
        totals = [0]*3
        for over, (runs, scores) in enumerate(cases):
            for uid, bucket in zip("abc", ("0-5","6-10","11+")):
                submit(self.db, "demo", uid, Prediction(innings=1, over=over, bucket=bucket))
            for _ in range(runs):
                append_ball(self.db, delivery={"extra":"wide"})
            for _ in range(6):
                event = append_ball(self.db, delivery={})
            with self.db.transaction(write=True) as c:
                settle(c, event)  # processing the result twice must be harmless
            totals = [x+y for x,y in zip(totals,scores)]
            board = leaderboard(self.db, "demo")["leaderboard"]
            self.assertEqual(board,event["leaderboard"])
            self.assertEqual({r["user_id"]:r["points"] for r in board},dict(zip("abc",totals)))
            self.assertEqual([r["scored"] for r in board],[over+1]*3)
        with TestClient(create_app(self.settings)) as restarted:
            self.assertEqual(restarted.get("/api/matches/demo/leaderboard").json()["leaderboard"],board)

    def test_validation_and_first_extra_locks(self):
        path = "/api/matches/demo/predictions"
        body = dict(innings=1,over=0,bucket="0-5")
        self.assertEqual(self.client.post(path,json=body).status_code,401)
        token = self.client.post("/api/auth/signup",json=dict(email="test@example.org",name="Fan",
                                                             password="local-testing")).json()["token"]
        self.client.headers["Authorization"] = "Bearer "+token
        for bad in [dict(innings=0),dict(over=True),dict(over=20),dict(bucket="7"),dict(points=10)]:
            self.assertEqual(self.client.post(path,json=body|bad).status_code,422)
        for bad in [dict(over=2),dict(innings=2),dict(cycle=2)]:
            self.assertEqual(self.client.post(path,json=body|bad).status_code,409)
        self.assertEqual(self.client.get("/api/matches/bad/leaderboard").status_code,404)
        self.assertEqual(self.client.post(path.replace("demo","bad"),json=body).status_code,404)
        append_ball(self.db,delivery={"extra":"no_ball"})
        self.assertEqual(self.client.post(path,json=body).status_code,409)
        self.assertEqual(self.client.post(path,json=body|dict(over=1)).status_code,200)

    def test_chase_void_and_cycle_reset(self):
        state = initial_state(1,2,2)
        with self.db.transaction(write=True) as c:
            c.execute("UPDATE matches SET state=? WHERE id='demo'",(json.dumps(state),))
        submit(self.db,"demo","a",Prediction(innings=2,over=0,bucket="0-5"))
        append_ball(self.db,delivery={})
        submit(self.db,"demo","a",Prediction(innings=2,over=1,bucket="11+"))
        event = append_ball(self.db,delivery={"bat_runs":4})
        self.assertEqual(event["leaderboard"][0]["points"],10)
        self.assertEqual(event["prediction_window"],dict(cycle=2,innings=1,over=0))
        with self.db.transaction() as c:
            self.assertEqual(c.execute("SELECT voided FROM predictions WHERE over_number=1").fetchone()["voided"],1)
        submit(self.db,"demo","a",Prediction(innings=1,over=0,bucket="11+",cycle=2))
        # The final table stays until somebody has points in the new match.
        final = event["leaderboard"]
        for _ in range(5):
            self.assertNotIn("leaderboard",append_ball(self.db,delivery={}))
            self.assertEqual(leaderboard(self.db,"demo"),dict(cycle=1,seq=get_matches(self.db)[0]["seq"],leaderboard=final))
        first = append_ball(self.db,delivery={"bat_runs":4})["leaderboard"]
        self.assertEqual([(row["user_id"],row["points"],row["scored"]) for row in first],[("a",0,1)])
        self.assertEqual(leaderboard(self.db,"demo")["cycle"],2)

    def test_an_over_nobody_predicted_brings_no_empty_table(self):
        for _ in range(6):
            event = append_ball(self.db,delivery={})
        self.assertEqual((event["over_finished"],event["result_bucket"],"leaderboard" in event),(True,"0-5",False))
        self.assertEqual(leaderboard(self.db,"demo"),dict(cycle=1,seq=6,leaderboard=[]))

    def test_last_over_and_atomic_rollback(self):
        state = initial_state()
        state["legal_balls"] = 115
        self.assertEqual(window(state),dict(cycle=1,innings=2,over=0))
        submit(self.db,"demo","a",Prediction(innings=1,over=0,bucket="0-5"))
        for _ in range(5):
            append_ball(self.db,delivery={})

        def fail_after_scoring(conn, event):
            settle(conn,event)
            raise RuntimeError("simulated write failure")

        with patch("app.store.settle",fail_after_scoring), self.assertRaises(RuntimeError):
            append_ball(self.db,delivery={})
        self.assertEqual(get_matches(self.db)[0]["seq"],5)
        self.assertEqual(leaderboard(self.db,"demo")["leaderboard"],[])
        self.assertEqual(append_ball(self.db,delivery={})["leaderboard"][0]["points"],10)
