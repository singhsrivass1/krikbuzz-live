"""Run only with the disposable CI PostgreSQL service."""
import os
import psycopg
from app.config import Settings
from app.cutover import migrate
from app.db import Database
from app.store import seed_demo, append_ball

url = os.environ["TEST_POSTGRES_URL"]
assert url.endswith("/krikbuzz_test")
target = url.rsplit("/", 1)[0] + "/krikbuzz_copy"
with psycopg.connect(url, autocommit=True) as conn:
    conn.execute("CREATE DATABASE krikbuzz_copy")
settings = Settings(database_url=url)
source = Database(settings)
source.initialize()
seed_demo(source)
ball = append_ball(source)
migrate(source, settings, target)
migrate(Database(settings), settings, target)
with psycopg.connect(target) as conn:
    assert conn.execute("SELECT seq FROM matches WHERE id='demo'").fetchone()[0] == ball["seq"]
    assert conn.execute("SELECT count(*) FROM balls WHERE match_id='demo'").fetchone()[0] == ball["seq"]
print("Verified one-time PostgreSQL cutover and restart")
