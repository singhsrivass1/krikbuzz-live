import re
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
from app.store import append_ball

class ContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.settings = Settings(sqlite_path=str(Path(self.temp.name) / "test.sqlite3"),
                                 simulator_enabled=False, admin_email="admin@example.test",
                                 admin_password="Testing-only-password-2026")
        self.app = create_app(self.settings)
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp.cleanup()

    def signup(self):
        return self.client.post("/api/auth/signup", json={
            "email": "fan@example.test", "name": "Fan", "password": "test-password"
        })

    def test_health_and_match_contract(self):
        self.assertEqual(self.client.get("/api/health").json(), {"status":"ok"})
        matches = self.client.get("/api/matches").json()
        self.assertEqual(matches[0]["id"], "demo")
        self.assertEqual(self.client.get("/api/matches/demo/balls?since=0").json(), {"balls":[]})
        self.assertEqual(self.client.get("/api/matches/missing/balls").status_code, 404)
        for since in (-1, 10**12):
            self.assertEqual(self.client.get(f"/api/matches/demo/balls?since={since}").json(), {"balls":[]})
        self.assertEqual(self.client.get("/api/matches/demo/balls?since=abc").status_code, 422)

    def test_page_is_never_stale_and_only_runs_our_own_scripts(self):
        for path in ("/", "/js/app.js", "/sw.js"):
            response = self.client.get(path)
            self.assertEqual((response.status_code, response.headers["cache-control"]), (200, "no-cache"), path)
            self.assertIn("default-src 'self'", response.headers["content-security-policy"], path)
        self.assertNotIn("content-security-policy", self.client.get("/api/matches").headers)
        self.assertNotIn("content-security-policy", self.client.get("/docs").headers)

    def test_page_files_are_compressed_and_sent_only_when_they_changed(self):
        packed = self.client.get("/style.css", headers={"accept-encoding": "gzip"})
        plain = self.client.get("/style.css", headers={"accept-encoding": "identity"})
        self.assertEqual((packed.headers["content-encoding"], packed.headers["content-type"]), ("gzip", "text/css; charset=utf-8"))
        self.assertNotIn("content-encoding", plain.headers)
        self.assertEqual(packed.text, plain.text)
        self.assertLess(int(packed.headers["content-length"]) * 2, int(plain.headers["content-length"]))
        again = self.client.get("/style.css", headers={"if-none-match": packed.headers["etag"]})
        self.assertEqual((again.status_code, again.content), (304, b""))
        head = self.client.head("/")
        self.assertEqual((head.status_code, head.content, self.client.get("/index.html").text), (200, b"", self.client.get("/").text))
        for path in ("/app.py", "/js/", "/../app/main.py", "/js/unknown.js"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_the_offline_copy_has_every_file_of_the_page(self):
        """The service worker saves a list of files. One that is missing, or misspelt, would break the page offline."""
        web = Path(__file__).resolve().parent.parent / "web"
        worker = (web / "sw.js").read_text()
        for script in (web / "js").glob("*.js"):
            self.assertIn(f'"{script.stem}"', worker)
        for path in re.findall(r'"(/[\w./-]*)"', worker.split("self.addEventListener")[0]):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_signup_login_and_duplicate_rejection(self):
        response = self.signup()
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["user"]["role"], "fan")
        self.assertNotIn("password_hash", data["user"])
        self.assertEqual(self.signup().status_code, 409)
        login = self.client.post("/api/auth/login", json={"email":"FAN@example.test", "password":"test-password"})
        self.assertEqual(login.json()["user"]["id"], data["user"]["id"])
        bad = self.client.post("/api/auth/login", json={"email":"fan@example.test","password":"wrong-password"})
        self.assertEqual(bad.status_code, 401)

    def test_roles_and_admin_only_simulation(self):
        path = "/api/matches/demo/simulate"
        self.assertEqual(self.client.post(path).status_code, 401)
        spoof = self.client.post("/api/auth/signup", json={"email":"spoof@example.test",
                                "password":"test-password","name":"Spoof","role":"admin"})
        self.assertEqual(spoof.status_code, 422)
        fan_token = self.signup().json()["token"]
        self.assertEqual(self.client.post(path, headers={"Authorization":f"Bearer {fan_token}"}).status_code, 403)
        self.assertEqual(self.client.post(path, headers={"Authorization":"Bearer invalid"}).status_code, 401)
        admin_token = self.client.post("/api/auth/login", json={"email":"admin@example.test",
                                      "password":"Testing-only-password-2026"}).json()["token"]
        delivered = self.client.post(path, headers={"Authorization":f"Bearer {admin_token}"})
        self.assertEqual(delivered.status_code, 200)
        self.assertEqual(delivered.json()["seq"], 1)

    def test_concurrent_writes_are_gap_free_and_persisted(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            events = list(pool.map(lambda _: append_ball(self.app.state.db, delivery={"bat_runs":1}), range(32)))
        self.assertEqual(sorted(event["seq"] for event in events), list(range(1, 33)))
        replay = self.client.get("/api/matches/demo/balls?since=27").json()["balls"]
        self.assertEqual([e["seq"] for e in replay], list(range(28,33)))
        restarted = create_app(self.settings)
        with TestClient(restarted) as client:
            state = client.get("/api/matches").json()[0]
            self.assertEqual(state["seq"], 32)
            self.assertEqual(state["scoreboard"]["runs"], 32)

    def test_live_simulator_produces_sequenced_balls(self):
        settings = Settings(sqlite_path=str(Path(self.temp.name) / "sim.sqlite3"), ball_interval=0.1)
        with TestClient(create_app(settings)) as client:
            deadline = time.monotonic() + 2
            balls = []
            while time.monotonic() < deadline:
                balls = client.get("/api/matches/demo/balls").json()["balls"]
                if len(balls) >= 3:
                    break
                time.sleep(0.05)
            self.assertGreaterEqual(len(balls),3)
            self.assertEqual([ball["seq"] for ball in balls], list(range(1, len(balls)+1)))
