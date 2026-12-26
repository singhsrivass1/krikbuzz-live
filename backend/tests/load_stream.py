"""Real loopback Uvicorn test. Each run owns its isolated database and port."""
import asyncio
import json
import math
import os
import socket
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import httpx
import uvicorn
from websockets.asyncio.client import connect

from app.config import Settings
from app.main import create_app
from app.store import append_ball, seed_demo


async def exercise(count, directory):
    settings = Settings(sqlite_path=str(Path(directory) / "load.sqlite3"),
                        database_url=os.getenv("TEST_POSTGRES_URL", ""), ball_interval=0.15)
    app = create_app(settings)
    db = app.state.db
    db.initialize()
    seed_demo(db)
    # Exercise multi-page replay for a late joiner.
    if not settings.database_url:
        for _ in range(260):
            append_ball(db)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="websockets-sansio"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(60):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("startup failed")
                await asyncio.sleep(.01)
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as api:
                async def current():
                    matches = (await api.get("/api/matches")).raise_for_status().json()
                    return next(m["seq"] for m in matches if m["id"] == "demo")

                start = await current()
                ready = asyncio.Barrier(count)
                timings = []
                reconnects = []
                observed = [[] for _ in range(count)]
                windows = []

                async def fan(i):
                    cursor = start
                    for wave in range(3):
                        if wave:
                            # Wait for three committed events even on busy CI runners.
                            await ready.wait()
                            if i == 0:
                                while await current() < cursor + 3:
                                    await asyncio.sleep(.05)
                            await ready.wait()
                            await asyncio.sleep((i % 4) * .015)
                        began = time.monotonic()
                        async with connect(f"ws://127.0.0.1:{port}/ws?matchId=demo&since={cursor}",
                                           compression=None) as ws:
                            await ready.wait()
                            if i == 0:
                                windows.append(await current())
                            await ready.wait()
                            boundary = windows[wave]
                            if wave:
                                assert boundary - cursor >= 3
                            while cursor < boundary + 10:
                                raw = await ws.recv()
                                now = time.time()
                                event = json.loads(raw)
                                assert event["type"] == "ball" and event["seq"] == cursor + 1
                                cursor += 1
                                observed[i].append(event)
                                if wave and cursor == boundary:
                                    reconnects.append((time.monotonic() - began) * 1000)
                                if cursor > boundary:
                                    timings.append((now - datetime.fromisoformat(event["timestamp"]).timestamp()) * 1000)
                            if wave == 0 and i % 2:
                                ws.transport.abort()

                async def late_join():
                    async with connect(f"ws://127.0.0.1:{port}/ws?matchId=demo&since=0") as ws:
                        for seq in range(1, start + 3):
                            assert json.loads(await ws.recv())["seq"] == seq
                            if seq % 50 == 0:
                                await asyncio.sleep(.055)

                await asyncio.gather(late_join(), *(fan(i) for i in range(count)))
                reference = (await api.get(f"/api/matches/demo/balls?since={start}")).json()["balls"]
                assert all(events == reference[:windows[-1] + 10 - start] for events in observed)
                assert len(timings) == count * 30 and len(reconnects) == count * 2
                for label, values in [("live_ms", timings), ("reconnect_to_boundary_ms", reconnects)]:
                    values.sort()
                    print(label, len(values), {p:round(values[math.ceil(len(values)*p/100)-1], 2)
                                             for p in (50,95,99,100)})
                print("clients", count, "events", sum(map(len,observed)), "windows", windows,
                      "start", start, "gaps/duplicates/content mismatches: 0")
                assert max(timings) < 1000
    finally:
        server.should_exit = True
        await task
        sock.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(exercise(int(sys.argv[1]) if len(sys.argv)>1 else 64, folder))
