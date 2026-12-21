import unittest
from app.cricket import initial_state, transition, scoreboard

class CricketTests(unittest.TestCase):
    def test_legal_balls_run_rate_and_extras(self):
        state = initial_state()
        for delivery in [{"bat_runs": 4}, {"extra": "wide"}, {"extra": "no_ball", "bat_runs": 1},
                         {"bat_runs": 2}, {"wicket": True}, {}, {}, {}]:
            state, event = transition(state, **delivery)
        score = scoreboard(state)
        self.assertEqual((score["runs"], score["wickets"], score["overs"], score["run_rate"]), (9, 1, "1.0", 9.0))
        self.assertTrue(event["over_finished"])
        self.assertEqual(event["over_runs"], 9)
        self.assertEqual(state["over_runs"], 0)

    def test_transition_does_not_mutate_previous_snapshot(self):
        state = initial_state()
        updated, event = transition(state, bat_runs=4)
        self.assertEqual(state["runs"], 0)
        self.assertEqual(updated["runs"], 4)
        self.assertEqual(event["scoreboard"]["batters"], updated["batters"])

    def test_innings_chase_and_loop(self):
        state = initial_state()
        state["legal_balls"] = 119
        state["runs"] = 5
        state, event = transition(state)
        self.assertTrue(event["scoreboard"]["complete"])
        state, event = transition(state, bat_runs=6)
        self.assertEqual(event["innings"], 2)
        self.assertEqual(event["scoreboard"]["target"], 6)
        self.assertTrue(event["scoreboard"]["complete"])
        state, event = transition(state)
        self.assertEqual((event["cycle"], event["innings"], event["scoreboard"]["runs"]), (2, 1, 0))

    def test_all_out(self):
        state = initial_state()
        for _ in range(10):
            state, event = transition(state, wicket=True)
        self.assertEqual(state["wickets"], 10)
        self.assertTrue(state["complete"])

    def test_illegal_delivery_combinations_rejected(self):
        with self.assertRaises(ValueError):
            transition(initial_state(), extra="wide", wicket=True)
