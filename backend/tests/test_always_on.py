"""The free server stays awake, the match pauses when nobody is there, and logins are protected."""
import tempfile
import time
import unittest
from datetime import datetime

from fastapi.testclient import TestClient

from app.auth import DEMO_LOGINS
from app.config import Settings
from app.keepalive import INDIA, should_stay_awake
from app.main import create_app


def wait_for(condition, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(.02)
    return False


class PauseTests(unittest.TestCase):
    def test_match_waits_for_the_next_visitor(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(sqlite_path=folder + "/db", ball_interval=.1)
            with TestClient(create_app(settings)) as api:
                hub = api.app.state.hub
                newest = lambda: hub.histories["demo"].last  # read from memory, so this is not a visit
                self.assertTrue(wait_for(lambda: newest() >= 2))

                hub.last_visit -= 16 * 60  # nobody for 16 minutes
                time.sleep(.3)
                paused_at = newest()
                api.get("/api/health")  # our own keep-awake visit does not count
                time.sleep(.5)
                self.assertEqual(newest(), paused_at)

                api.get("/api/matches")
                self.assertTrue(wait_for(lambda: newest() > paused_at, 1))

                with api.websocket_connect(f"/ws?matchId=demo&since={newest()}") as ws:
                    hub.last_visit -= 16 * 60  # a fan who only watches keeps the match going
                    first = ws.receive_json()["seq"]
                    self.assertEqual([ws.receive_json()["seq"] for _ in range(4)], list(range(first + 1, first + 5)))

    def test_pause_can_be_turned_off(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(sqlite_path=folder + "/db", ball_interval=.1, pause_minutes=0)
            with TestClient(create_app(settings)) as api:
                hub = api.app.state.hub
                hub.last_visit -= 10**6
                self.assertTrue(wait_for(lambda: hub.histories["demo"].last >= 3))

    def test_awake_round_the_clock_until_the_results(self):
        for when, awake in (("2026-12-28 03:00", True), ("2027-01-11 23:59", True), ("2027-01-12 03:00", False),
                            ("2027-01-31 07:59", False), ("2027-01-31 08:00", True), ("2027-01-31 23:59", True)):
            self.assertEqual(should_stay_awake(datetime.fromisoformat(when).replace(tzinfo=INDIA)), awake, when)


class LoginTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = Settings(sqlite_path=folder.name + "/db", simulator_enabled=False, demo_logins=True)
        self.api = self.enterContext(TestClient(create_app(self.settings)))

    def login(self, email, password):
        return self.api.post("/api/auth/login", json={"email": email, "password": password})

    def test_demo_logins_work_and_survive_a_restart(self):
        with TestClient(create_app(self.settings)):
            for email, password, name, role in DEMO_LOGINS:
                user = self.login(email, password).json()["user"]
                self.assertEqual((user["name"], user["role"]), (name, role))

    def test_demo_admin_can_only_bowl_sixty_extra_balls_a_minute(self):
        email, password, _, _ = DEMO_LOGINS[1]
        headers = {"Authorization": "Bearer " + self.login(email, password).json()["token"]}
        codes = [self.api.post("/api/matches/demo/simulate", headers=headers).status_code for _ in range(62)]
        self.assertEqual(codes, [200] * 60 + [429] * 2)

    def test_password_guessing_is_slowed_down(self):
        email, password, _, _ = DEMO_LOGINS[0]
        codes = [self.login(email, "wrong password").status_code for _ in range(12)]
        self.assertEqual(codes, [401] * 10 + [429] * 2)
        self.assertEqual(self.login(email, password).status_code, 429)
        self.assertEqual(self.login(*DEMO_LOGINS[1][:2]).status_code, 200)
