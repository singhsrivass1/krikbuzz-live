import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from app.store import append_ball
from app.stream import Hub


class StreamTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        app = create_app(Settings(sqlite_path=str(Path(temp.name)/"ws.sqlite3"),
                                  simulator_enabled=False, admin_email="admin@example.test",
                                  admin_password="local-test-password"))
        self.client = self.enterContext(TestClient(app))
        self.db = app.state.db

    def test_bad_cursor_and_match(self):
        for params in ("matchId=demo&since=1", "matchId=unknown", "matchId=demo&since=-1"):
            with self.assertRaises(WebSocketDisconnect) as caught:
                with self.client.websocket_connect("/ws?" + params) as ws:
                    ws.receive_json()
            self.assertEqual(caught.exception.code, 1008)

    def test_replay_then_concurrent_admin_deliveries(self):
        for _ in range(5):
            append_ball(self.db)
        token = self.client.post("/api/auth/login", json={
            "email":"admin@example.test", "password":"local-test-password"}).json()["token"]
        with self.client.websocket_connect("/ws?matchId=demo&since=2") as ws:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=6) as pool:
                responses = list(pool.map(lambda _: self.client.post("/api/matches/demo/simulate",
                                      headers={"Authorization":"Bearer " + token}), range(12)))
            self.assertTrue(all(r.status_code == 200 for r in responses))
            self.assertEqual([ws.receive_json()["seq"] for _ in range(15)], list(range(3, 18)))


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_overlap_is_deduplicated_and_gap_closes(self):
        hub = Hub(None)
        sent = []

        class Socket:
            async def send_text(self, data):
                sent.append(json.loads(data)["seq"])

        with hub.subscribe("demo") as queue:
            for seq in (5, 6, 8):
                hub.publish({"seq":seq, "matchId":"demo"})
            code = await asyncio.wait_for(hub.send(Socket(), "demo", 5, 5, queue), 1)
            self.assertEqual(code, 1013)
            self.assertEqual(sent, [6])

    async def test_overflow_isolated_from_fast_peer_and_other_match(self):
        hub = Hub(None)
        with hub.subscribe("demo") as slow, hub.subscribe("demo") as fast, hub.subscribe("other") as other:
            for seq in range(1, 130):
                hub.publish({"seq":seq, "matchId":"demo"})
                self.assertEqual(fast.get_nowait()[0], seq)
            self.assertIsNone(slow.get_nowait())
            self.assertTrue(other.empty())
        self.assertFalse(hub.listeners)
