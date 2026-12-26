"""The full ball history: every ball after seq, from memory, whatever happened before."""
import asyncio
import json
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import history
from app.config import Settings
from app.db import Database
from app.history import History
from app.main import create_app
from app.store import append_ball, seed_demo


def seqs(balls):
    return [ball["seq"] for ball in balls]


class RestTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = Settings(sqlite_path=folder.name + "/db", simulator_enabled=False)
        self.app = create_app(self.settings)
        self.api = self.enterContext(TestClient(self.app))

    def balls(self, since=0, api=None):
        return (api or self.api).get(f"/api/matches/demo/balls?since={since}").json()["balls"]

    def test_every_ball_after_seq(self):
        self.assertEqual(self.balls(), [])
        stored = [append_ball(self.app.state.db) for _ in range(12)]
        self.assertEqual(self.balls(), stored)
        self.assertEqual(self.balls(9), stored[9:])
        self.assertEqual(self.balls(12), [])
        self.assertEqual(self.balls(999), [])

    def test_a_restart_and_a_second_server_see_the_same_balls(self):
        stored = [append_ball(self.app.state.db) for _ in range(5)]
        with TestClient(create_app(self.settings)) as second:
            self.assertEqual(self.balls(0, second), stored)
            stored.append(append_ball(self.app.state.db))  # the second server gets no message about this one
            self.assertEqual(self.balls(0, second), stored)
            self.assertEqual(self.balls(0), stored)

    def test_balls_older_than_memory_come_from_the_database(self):
        with patch.multiple(history, KEEP=20, PAGE=7):
            stored = [append_ball(self.app.state.db) for _ in range(60)]
            self.assertEqual(self.balls(0), stored)
            kept = self.app.state.hub.histories["demo"]
            self.assertGreater(kept.first, 30)
            self.assertLess(len(kept.balls), 20 + 7)
            for since in (0, 1, 32, kept.first - 2, kept.first - 1, kept.first, 59):
                self.assertEqual(self.balls(since), stored[since:], since)
            with self.api.websocket_connect("/ws?matchId=demo&since=3") as ws:
                self.assertEqual([ws.receive_json()["seq"] for _ in range(57)], list(range(4, 61)))


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_nobody_gets_a_half_loaded_history(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(history, "PAGE", 2):
            db = Database(Settings(sqlite_path=folder + "/db"))
            db.initialize()
            seed_demo(db)
            for _ in range(30):
                append_ball(db)
            kept = History(db, "demo")
            first = asyncio.create_task(kept.catch_up())
            while not kept.balls:
                await asyncio.sleep(0)
            self.assertLess(kept.last, 30)  # still loading when the others arrive
            self.assertEqual(await asyncio.gather(*(kept.catch_up() for _ in range(5))), [30] * 5)
            self.assertEqual(await first, 30)

    async def test_no_database_work_while_balls_arrive_in_order(self):
        with patch.object(history, "newest_seq", side_effect=[0, 9]) as asked, patch.object(history, "stored_balls") as read:
            kept = History(None, "demo")
            self.assertEqual(await kept.catch_up(), 0)
            for seq in range(1, 6):
                kept.add(seq, "{}")
                self.assertEqual(await kept.catch_up(), seq)
            self.assertEqual(asked.call_count, 1)
            read.return_value = [(seq, "{}") for seq in range(6, 10)]
            kept.add(8, "{}")  # 6 and 7 never arrived
            self.assertEqual(await kept.catch_up(), 9)
            self.assertEqual(kept.last, 9)

    async def test_a_missed_ball_is_filled_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Database(Settings(sqlite_path=folder + "/db"))
            db.initialize()
            seed_demo(db)
            kept = History(db, "demo")
            texts = [json.dumps(append_ball(db)) for _ in range(6)]
            for seq in (1, 2, 4, 5):  # the message about ball 3 was lost
                kept.add(seq, texts[seq - 1])
            self.assertEqual(kept.last, 2)
            self.assertEqual(await asyncio.gather(*(kept.catch_up() for _ in range(5))), [6] * 5)
            self.assertEqual([page async for page in kept.pages(0, 6)], [texts])
            self.assertEqual([page async for page in kept.pages(4, 5)], [[texts[4]]])
            self.assertIsNone(await History(db, "unknown").catch_up())
