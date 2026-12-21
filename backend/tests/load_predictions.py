"""Real HTTP and WebSocket contention against an isolated match in a test DB."""
import asyncio
import json
import os
import socket
import tempfile
import time
from contextlib import AsyncExitStack
from unittest.mock import patch
from uuid import uuid4

import httpx
import uvicorn
from websockets.asyncio.client import connect

from app.auth import issue_token
from app.config import Settings
from app.cricket import initial_state
from app.main import create_app


async def exercise(folder):
    settings = Settings(sqlite_path=folder+"/test.sqlite3", simulator_enabled=False,
                        database_url=os.getenv("TEST_POSTGRES_URL",""))
    app = create_app(settings)
    db = app.state.db
    db.initialize()
    match = uuid4().hex
    path = f"/api/matches/{match}"
    ids = [match+f"-{i:02}" for i in range(65)]
    headers = []
    with db.transaction(write=True) as conn:
        conn.execute("INSERT INTO matches(id,state) VALUES (?,?)",(match,json.dumps(initial_state())))
        for i, uid in enumerate(ids):
            conn.execute("INSERT INTO users VALUES (?,?,?,?,?)",
                         (uid,uid+"@example.test",f"Fan {i}","unused","admin" if i==64 else "fan"))
            headers.append({"Authorization":"Bearer "+issue_token({"id":uid},settings.jwt_secret)})

    sock = socket.socket()
    sock.bind(("127.0.0.1",0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app,log_level="warning",ws="websockets-sansio"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(90), AsyncExitStack() as stack:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("startup failed")
                await asyncio.sleep(.01)
            api = await stack.enter_async_context(httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}",timeout=25,trust_env=False))
            url = f"ws://127.0.0.1:{port}/ws?matchId={match}&since="
            sockets = await asyncio.gather(*(stack.enter_async_context(connect(url+"0")) for _ in range(64)))
            buckets = ["0-5","6-10","11+"]

            async def predict(i, over, choice=None):
                body = dict(innings=1, over=over, bucket=choice or buckets[i%3])
                return await api.post(path+"/predictions",headers=headers[i],json=body)

            async def ball(delivery):
                with patch("app.store.sample_delivery",return_value=delivery):
                    response = await api.post(path+"/simulate",headers=headers[-1])
                return response.raise_for_status().json()

            async def board():
                return (await api.get(path+"/leaderboard")).raise_for_status().json()

            assert (await predict(64,0)).status_code == 403
            attempts = await asyncio.gather(*(predict(0,0,buckets[i%3]) for i in range(64)))
            assert sorted(r.status_code for r in attempts) == [200]+[409]*63
            winner = next(r.json()["bucket"] for r in attempts if r.status_code==200)
            print("64 competing choices, exactly one winner",winner)
            expected = {}
            seq = 0
            for over, runs in enumerate([5,6,10,11]):
                fixed = await asyncio.gather(*(predict(i,over) for i in range(int(over==0),32)))
                assert all(r.status_code==200 for r in fixed)
                # Make the first delivery a wide, so the legal ball count cannot identify the lock.
                competing = [predict(i,over) for i in range(32,64)]
                competing.insert(16,ball({"extra":"wide"}))
                replies = list(await asyncio.gather(*competing))
                first = replies.pop(16)
                assert first["seq"] == seq+1
                accepted = list(range(32))
                for i,r in enumerate(replies,32):
                    assert r.status_code in (200,409)
                    if r.status_code==200:
                        assert r.json()["accepted_seq"] == seq
                        accepted.append(i)
                late = await asyncio.gather(*(predict(i,over) for i in range(64)))
                assert all(r.status_code==409 for r in late)
                with db.transaction() as conn:
                    rows = conn.execute("SELECT * FROM predictions WHERE match_id=? AND over_number=?",
                                        (match,over)).fetchall()
                assert sorted(r["user_id"] for r in rows)==[ids[i] for i in accepted]
                assert all(r["accepted_seq"]==seq for r in rows)
                matrix = [[10,3,0],[3,10,3],[3,10,3],[0,3,10]][over]
                for i in accepted:
                    choice = winner if i==0 and over==0 else buckets[i%3]
                    record = expected.setdefault(ids[i],dict(user_id=ids[i],name=f"Fan {i}",points=0,scored=0))
                    record["points"] += matrix[buckets.index(choice)]
                    record["scored"] += 1
                before = await board()
                for value in ([4,0],[4,1],[6,3],[6,4])[over]+[0,0,0]:
                    await ball({"bat_runs":value})
                started = time.monotonic()
                async def receive(ws):
                    for n in range(seq+1,seq+8):
                        event = json.loads(await ws.recv())
                        assert event["seq"]==n
                        if n<seq+7:
                            assert "leaderboard" not in event
                    return event, (time.monotonic()-started)*1000

                final, reads, received = await asyncio.gather(
                    ball({}), asyncio.gather(*(board() for _ in range(32))),
                    asyncio.gather(*(receive(ws) for ws in sockets)))
                seq += 7
                after = await board()
                assert all(r["leaderboard"] == (after if r["seq"]==seq else before)["leaderboard"]
                           for r in reads)
                assert after["seq"]==seq and final["over_runs"]==runs
                assert after["leaderboard"]==sorted(expected.values(),key=lambda x:(-x["points"],x["user_id"]))
                assert final["leaderboard"]==after["leaderboard"]
                assert all(e==final for e,_ in received)
                async with connect(url+str(seq-1)) as replay:
                    assert json.loads(await replay.recv())==final
                print("over",over,"runs",runs,"accepted",len(accepted),"late rejected 64",
                      "64 matching live boards, max ms including HTTP contention",round(max(t for _,t in received),1))
    finally:
        server.should_exit = True
        await task
        sock.close()


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(exercise(folder))
