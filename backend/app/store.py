"""Commit the match projection and corresponding ball event atomically."""
import json
from datetime import datetime, timezone
from .commentary import Commentary
from .predictions import locked_match, settle, window
from .stats import recap
from .cricket import initial_state, scoreboard, transition, sample_delivery

def seed_demo(db):
    with db.transaction(write=True) as conn:
        conn.execute("INSERT INTO matches(id, seq, state) VALUES (?, 0, ?) ON CONFLICT(id) DO NOTHING",
                     ("demo", json.dumps(initial_state())))

def get_matches(db):
    with db.transaction() as conn:
        rows = conn.execute("SELECT id, seq, state FROM matches ORDER BY id").fetchall()
        matches = []
        for row in rows:
            state = json.loads(row["state"])
            matches.append({"id": row["id"], "seq": row["seq"], "scoreboard": scoreboard(state),
                            "prediction_window": window(state)})
        return matches

def append_ball(db, match_id="demo", delivery=None, describe=Commentary().describe):
    with db.transaction(write=True) as conn:
        # SQLite obtains a write lock at BEGIN IMMEDIATE; Postgres locks only this match row.
        row = locked_match(conn, match_id)
        state, event = transition(json.loads(row["state"]), **(sample_delivery() if delivery is None else delivery))
        seq = row["seq"] + 1
        event.update(type="ball", seq=seq, matchId=match_id, timestamp=datetime.now(timezone.utc).isoformat())
        event["prediction_window"] = window(state)
        event.update(describe(event))
        settle(conn, event)
        if event["scoreboard"]["complete"]:
            rows = conn.execute("SELECT payload FROM balls WHERE match_id=? AND cycle=? AND innings=? ORDER BY seq",
                                (match_id, event["cycle"], event["innings"])).fetchall()
            event.update(recap([json.loads(row["payload"]) for row in rows] + [event]))
        conn.execute("INSERT INTO balls(match_id, seq, cycle, innings, over_number, payload) VALUES (?, ?, ?, ?, ?, ?)",
                     (match_id, seq, event["cycle"], event["innings"], event["over"], json.dumps(event)))
        conn.execute("UPDATE matches SET seq=?, state=? WHERE id=?", (seq, json.dumps(state), match_id))
        return event
