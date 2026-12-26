"""One-time copy from a quiescent PostgreSQL deployment to an empty database."""
import logging
from dataclasses import replace
from .db import Database

TABLES = ("users", "matches", "balls", "predictions", "chat_messages", "chat_slots",
          "insights", "phrases", "push_config", "push_devices")


def migrate(source, settings, target_url):
    target = Database(replace(settings, database_url=target_url))
    try:
        target.initialize()
        with target.transaction(write=True) as dst:
            dst.execute("SELECT pg_advisory_xact_lock(726401)")
            dst.execute("CREATE TABLE IF NOT EXISTS krikbuzz_cutover (id INT PRIMARY KEY)")
            if dst.execute("SELECT id FROM krikbuzz_cutover WHERE id=1").fetchone():
                return
            if any(dst.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in TABLES):
                raise RuntimeError("Refusing migration into a nonempty database")
            source.initialize()
            with source.transaction() as src:
                src.execute("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE MODE NOWAIT")
                counts = {}
                for table in TABLES:
                    count = src.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]
                    with src.raw.cursor().copy(f"COPY {table} TO STDOUT") as reader, \
                         dst.raw.cursor().copy(f"COPY {table} FROM STDIN") as writer:
                        for block in reader:
                            writer.write(block)
                    if count != dst.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]:
                        raise RuntimeError(f"Copy count mismatch for {table}")
                    counts[table] = count
                if not dst.execute("SELECT 1 FROM matches WHERE id='demo'").fetchone():
                    raise RuntimeError("Source lacks demo match")
                dst.execute("INSERT INTO krikbuzz_cutover VALUES (1)")
        logging.warning("Postgres migration verified %s", counts)
    finally:
        target.close()
        source.close()
