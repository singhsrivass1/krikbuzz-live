"""Serialize predictions and deliveries on the same match row."""
import json
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .cricket import OVERS


class Prediction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    innings: int = Field(ge=1, le=2)
    over: int = Field(ge=0, lt=OVERS)
    bucket: Literal["0-5", "6-10", "11+"]
    cycle: int | None = Field(default=None, ge=1)


def locked_match(conn, match):
    suffix = " FOR UPDATE" if conn.postgres else ""
    row = conn.execute("SELECT seq,state FROM matches WHERE id=?" + suffix, (match,)).fetchone()
    if row is None:
        raise KeyError(match)
    return row


def window(state):
    cycle, innings = state["cycle"], state["innings"]
    legal = state["legal_balls"]
    # Extras always add at least one run, even before the first legal delivery.
    started = bool(legal % 6 or state["over_runs"])
    over = legal // 6 + int(started)
    if state["complete"] or over >= OVERS:
        cycle += int(innings == 2)
        innings = 3 - innings
        over = 0
    return {"cycle": cycle, "innings": innings, "over": over}


def submit(db, match, user, body):
    with db.transaction(write=True) as conn:
        row = locked_match(conn, match)
        target = window(json.loads(row["state"]))
        if (body.innings != target["innings"] or body.over != target["over"]
                or body.cycle not in (None, target["cycle"])):
            raise HTTPException(409, "This over has started or is not open yet. Predict the next one.")
        result = conn.execute(
            """INSERT INTO predictions(match_id,cycle,innings,over_number,user_id,bucket,accepted_seq)
               VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
            (match, target["cycle"], body.innings, body.over, user, body.bucket, row["seq"]))
        if result.rowcount != 1:
            raise HTTPException(409, "You have already predicted this over.")
        return {**target, "bucket": body.bucket, "accepted_seq": row["seq"]}


def my_predictions(db, match, user):
    """A fan's newest predictions, with points once the over is finished."""
    with db.transaction() as conn:
        rows = conn.execute(
            """SELECT cycle,innings,over_number,bucket,points,voided FROM predictions WHERE match_id=? AND user_id=?
               ORDER BY cycle DESC,innings DESC,over_number DESC LIMIT 20""", (match, user)).fetchall()
    return [{"cycle": row["cycle"], "innings": row["innings"], "over": row["over_number"], "bucket": row["bucket"],
             "points": row["points"], "void": bool(row["voided"])} for row in rows]


def leaders(conn, match, cycle):
    rows = conn.execute(
        """SELECT p.user_id, u.name, SUM(p.points) AS points, COUNT(*) AS scored
           FROM predictions p JOIN users u ON u.id=p.user_id
           WHERE p.match_id=? AND p.cycle=? AND p.points IS NOT NULL
           GROUP BY p.user_id,u.name ORDER BY points DESC,p.user_id""", (match, cycle))
    return [dict(row) for row in rows.fetchall()]


def standings(conn, match, cycle):
    """Points in the match being played. Until its first points, the final table of the match before."""
    rows = leaders(conn, match, cycle)
    if not rows and (final := leaders(conn, match, cycle - 1)):
        return {"cycle": cycle - 1, "leaderboard": final}
    return {"cycle": cycle, "leaderboard": rows}


def leaderboard(db, match):
    with db.transaction() as conn:
        if conn.postgres:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        row = conn.execute("SELECT seq,state FROM matches WHERE id=?", (match,)).fetchone()
        if row is None:
            raise KeyError(match)
        return {"seq": row["seq"], **standings(conn, match, json.loads(row["state"])["cycle"])}


def settle(conn, event):
    match, cycle = event["matchId"], event["cycle"]
    if event["over_finished"]:
        runs = event["over_runs"]
        actual = "0-5" if runs <= 5 else "6-10" if runs <= 10 else "11+"
        conn.execute(
            """UPDATE predictions SET points=CASE
                 WHEN bucket=? THEN 10 WHEN bucket='6-10' OR ?='6-10' THEN 3 ELSE 0 END
               WHERE match_id=? AND cycle=? AND innings=? AND over_number=?
                 AND points IS NULL AND voided=0""",
            (actual, actual, match, cycle, event["innings"], event["over"]))
        if event["scoreboard"]["complete"]:
            conn.execute("""UPDATE predictions SET voided=1 WHERE match_id=? AND cycle=?
                         AND innings=? AND over_number>? AND points IS NULL""",
                         (match, cycle, event["innings"], event["over"]))
        event["result_bucket"] = actual
        if rows := leaders(conn, match, cycle):
            event["leaderboard"] = rows
