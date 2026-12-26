"""Small synchronous database boundary: SQLite for tests, Postgres for deployment."""
import sqlite3
from contextlib import closing, contextmanager

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS push_config (id INTEGER PRIMARY KEY, secret TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS push_devices (id TEXT PRIMARY KEY, owner TEXT NOT NULL, subscription TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
        password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('fan','admin'))
    )""",
    """CREATE TABLE IF NOT EXISTS matches (
        id TEXT PRIMARY KEY, seq INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS balls (
        match_id TEXT NOT NULL REFERENCES matches(id), seq INTEGER NOT NULL,
        cycle INTEGER NOT NULL, innings INTEGER NOT NULL, over_number INTEGER NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY(match_id, seq)
    )""",
    """CREATE TABLE IF NOT EXISTS predictions (
        match_id TEXT NOT NULL REFERENCES matches(id), cycle INTEGER NOT NULL,
        innings INTEGER NOT NULL, over_number INTEGER NOT NULL,
        user_id TEXT NOT NULL REFERENCES users(id),
        bucket TEXT NOT NULL CHECK(bucket IN ('0-5','6-10','11+')),
        accepted_seq INTEGER NOT NULL, points INTEGER CHECK(points IN (0,3,10)),
        voided INTEGER NOT NULL DEFAULT 0 CHECK(voided IN (0,1)),
        PRIMARY KEY(match_id,cycle,innings,over_number,user_id)
    )""",
    """CREATE TABLE IF NOT EXISTS insights (
        match_id TEXT NOT NULL, seq INTEGER NOT NULL, payload TEXT NOT NULL,
        PRIMARY KEY(match_id,seq), FOREIGN KEY(match_id,seq) REFERENCES balls(match_id,seq)
    )""",
    "CREATE TABLE IF NOT EXISTS phrases (kind TEXT NOT NULL, line TEXT NOT NULL, PRIMARY KEY(kind,line))",
    """CREATE TABLE IF NOT EXISTS chat_messages (
        match_id TEXT NOT NULL REFERENCES matches(id), id BIGINT NOT NULL,
        payload TEXT NOT NULL, PRIMARY KEY(match_id,id)
    )""",
    """CREATE TABLE IF NOT EXISTS chat_slots (
        ticket TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), stamp BIGINT NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS slots_by_user ON chat_slots(user_id,stamp)""",
    """CREATE INDEX IF NOT EXISTS balls_over ON balls(match_id, cycle, innings, over_number)""",
)

class Connection:
    def __init__(self, raw, postgres):
        self.raw = raw
        self.postgres = postgres

    def execute(self, sql, args=()):
        return self.raw.execute(sql.replace("?", "%s") if self.postgres else sql, args)

class Database:
    def __init__(self, settings):
        self.url = settings.database_url
        self.path = settings.sqlite_path
        self.pool = None
        if self.url:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            self.pool = ConnectionPool(
                self.url, open=False, min_size=1, max_size=6, timeout=8,
                kwargs={"row_factory": dict_row, "connect_timeout": 8, "sslmode": "require" if settings.production else "prefer"},
                check=ConnectionPool.check_connection,
            )

    def close(self):
        if self.pool:
            self.pool.close()

    @contextmanager
    def transaction(self, *, write=False):
        if self.pool:
            with self.pool.connection() as raw:
                yield Connection(raw, True)
            return
        raw = sqlite3.connect(self.path, timeout=10)
        try:
            raw.row_factory = sqlite3.Row
            raw.execute("PRAGMA foreign_keys=ON")
            raw.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield Connection(raw, False)
            raw.commit()
        except BaseException:
            raw.rollback()
            raise
        finally:
            raw.close()

    def initialize(self):
        if self.pool and self.pool.closed:
            self.pool.open(wait=True, timeout=15)
        if not self.url:
            with closing(sqlite3.connect(self.path)) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
        with self.transaction(write=True) as conn:
            for statement in SCHEMA:
                conn.execute(statement)
            if conn.postgres:
                # Supabase Data API roles must not be able to read password hashes or write scores.
                for table in ("users", "matches", "balls", "predictions", "chat_messages", "chat_slots", "insights", "phrases", "push_devices", "push_config"):
                    conn.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
