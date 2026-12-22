"""Stall the first provider request for longer than the timeout while 64 fans watch."""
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
from tests.test_insights import reply, lines


async def run(folder):
    started, timed_out = asyncio.Event(), asyncio.Event()
    calls = []

    async def provider(req):
        body = json.loads(req.content)
        calls.append(body)
        if len(calls)==1:
            started.set()
            try:
                await asyncio.sleep(20)
            finally:
                timed_out.set()
        return lines() if len(calls)==2 else reply([0,1,2])

    settings = Settings(sqlite_path=folder+"/db",database_url=os.getenv("TEST_POSTGRES_URL",""),
                        groq_key="fixture",simulator_enabled=False)
    app = create_app(settings, moderation_transport=httpx.MockTransport(provider))
    db = app.state.db
    db.initialize()
    match = uuid4().hex
    with db.transaction(write=True) as c:
        c.execute("INSERT INTO matches(id,state) VALUES (?,?)",(match,json.dumps(initial_state())))
        c.execute("INSERT INTO users VALUES (?,?,?,?,?)",(match,match+"@example.test","Admin","unused","admin"))
    headers = {"Authorization":"Bearer "+issue_token({"id":match},settings.jwt_secret)}
    sock = socket.socket()
    sock.bind(("127.0.0.1",0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app,log_level="warning",ws="websockets-sansio"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(35), AsyncExitStack() as stack:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("startup failed")
                await asyncio.sleep(.01)
            api = await stack.enter_async_context(httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}",trust_env=False))
            path = f"/api/matches/{match}"
            url = f"ws://127.0.0.1:{port}/ws?matchId={match}&since=0"
            clients = await asyncio.gather(*(stack.enter_async_context(connect(url)) for _ in range(64)))
            times = []
            for seq in range(1,11):
                start = time.monotonic()
                with patch("app.store.sample_delivery",return_value={"wicket":True}):
                    e = (await api.post(path+"/simulate",headers=headers)).raise_for_status().json()
                await started.wait()
                frames = await asyncio.gather(*(ws.recv() for ws in clients))
                times.append((time.monotonic()-start)*1000)
                assert e["seq"]==seq and e["commentary"] and all(json.loads(f)==e for f in frames)
            assert max(times)<1000 and not timed_out.is_set()
            print("640 ball receipts during stalled inference, worst round trip ms",round(max(times),2))
            await timed_out.wait()
            await app.state.editor.queue.join()
            records = (await api.get(path+"/insights")).raise_for_status().json()["insights"]
            assert len(records)==10 and records[0]["commentary_source"]=="fallback"
            assert len(calls)==3 and len(records[-1]["summary"])==3
            assert records[-1]["summary_source"]=="groq_selection"
            for rec in records[1:]:
                frames = await asyncio.gather(*(ws.recv() for ws in clients))
                assert all(json.loads(f)==dict(type="insight",matchId=match,**rec) for f in frames)
            print("576 recovered updates match stored content, 3 highlights, cached same-outcome wording")
    finally:
        server.should_exit = True
        await task
        sock.close()


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(run(folder))
