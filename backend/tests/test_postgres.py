"""Opt-in real Postgres integration; CI provisions an isolated database."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from app.config import Settings
from app.db import Database
from app.history import stored_balls
from app.store import seed_demo, append_ball, get_matches

@unittest.skipUnless(os.getenv("TEST_POSTGRES_URL"), "TEST_POSTGRES_URL not configured")
class PostgresTests(unittest.TestCase):
    def test_concurrent_replay(self):
        db = Database(Settings(database_url=os.environ["TEST_POSTGRES_URL"]))
        db.initialize()
        seed_demo(db)
        before = next(match["seq"] for match in get_matches(db) if match["id"] == "demo")
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: append_ball(db, delivery={"bat_runs":1}), range(12)))
        seqs = [seq for seq, _ in stored_balls(db, "demo", before, 100)]
        self.assertEqual(seqs, list(range(before + 1, before + 13)))
