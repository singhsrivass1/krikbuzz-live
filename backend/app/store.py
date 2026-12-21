"""Commit the match projection and corresponding ball event atomically."""
import json
from datetime import datetime, timezone
from .cricket import initial_state, scoreboard, transition, sample_delivery

def seed_demo(db):
    with db.transaction(write=True) as conn:
        conn.execute("INSERT INTO matches(id, seq, state) VALUES (?, 0, ?) ON CONFLICT(id) DO NOTHING",
                     ("demo", json.dumps(initial_state())))

def get_matches(db):
    with db.transaction() as conn:
        rows = conn.execute("SELECT id, seq, state FROM matches ORDER BY id").fetchall()
        return [{"id": row["id"], "seq": row["seq"], "scoreboard": scoreboard(json.loads(row["state"]))} for row in rows]

def get_balls(db, match_id, since):
    with db.transaction() as conn:
        if conn.execute("SELECT id FROM matches WHERE id=?", (match_id,)).fetchone() is None:
            raise KeyError(match_id)
        rows = conn.execute("SELECT payload FROM balls WHERE match_id=? AND seq>? ORDER BY seq",
                            (match_id, since)).fetchall()
        return [json.loads(row["payload"]) for row in rows]

def append_ball(db, match_id="demo", delivery=None):
    with db.transaction(write=True) as conn:
        # SQLite obtains a write lock at BEGIN IMMEDIATE; Postgres locks only this match row.
        query = "SELECT seq, state FROM matches WHERE id=?" + (" FOR UPDATE" if conn.postgres else "")
        row = conn.execute(query, (match_id,)).fetchone()
        if row is None:
            raise KeyError(match_id)
        state, event = transition(json.loads(row["state"]), **(sample_delivery() if delivery is None else delivery))
        seq = row["seq"] + 1
        event.update(type="ball", seq=seq, matchId=match_id, timestamp=datetime.now(timezone.utc).isoformat())
        conn.execute("INSERT INTO balls(match_id, seq, cycle, innings, over_number, payload) VALUES (?, ?, ?, ?, ?, ?)",
                     (match_id, seq, event["cycle"], event["innings"], event["over"], json.dumps(event)))
        conn.execute("UPDATE matches SET seq=?, state=? WHERE id=?", (seq, json.dumps(state), match_id))
        return event
