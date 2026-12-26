"""Real sockets and HTTP, controlled outbound moderation responses, isolated test matches."""
import asyncio
import json
import os
import socket
import tempfile
import time
from contextlib import AsyncExitStack
from uuid import uuid4

import httpx
import uvicorn
from websockets.asyncio.client import connect

from app.auth import issue_token
from app.config import Settings
from app.cricket import initial_state
from app.main import create_app
from tests.test_chat import verdict


async def run(folder):
    waiting = asyncio.Event()
    calls = []

    async def classify(request):
        if "cricket editor" in json.loads(request.content)["messages"][0]["content"]:
            return httpx.Response(503)
        text = json.loads(json.loads(request.content)["messages"][-1]["content"])["text"]
        calls.append(text)
        if text == "stall":
            waiting.set()
            await asyncio.sleep(12)
        await asyncio.sleep(.04)
        return verdict(text == "threat fixture")

    settings = Settings(sqlite_path=folder+"/chat.sqlite3", simulator_enabled=False,
                        database_url=os.getenv("TEST_POSTGRES_URL",""), groq_key="fixture")
    app = create_app(settings, moderation_transport=httpx.MockTransport(classify))
    db = app.state.db
    db.initialize()
    room = uuid4().hex
    other = uuid4().hex
    headers = []
    with db.transaction(write=True) as conn:
        for match in (room,other):
            conn.execute("INSERT INTO matches(id,state) VALUES (?,?)",(match,json.dumps(initial_state())))
        for i in range(18):
            uid = room+str(i)
            conn.execute("INSERT INTO users VALUES (?,?,?,?,?)",
                         (uid,uid+"@example.test",f"Fan {i}","unused","admin" if i==17 else "fan"))
            headers.append({"Authorization":"Bearer "+issue_token({"id":uid},settings.jwt_secret)})

    sock = socket.socket()
    sock.bind(("127.0.0.1",0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app,log_level="warning",ws="websockets-sansio"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(75), AsyncExitStack() as stack:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("startup failed")
                await asyncio.sleep(.01)
            api = await stack.enter_async_context(httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}",timeout=15,trust_env=False))

            async def listen(match):
                return await stack.enter_async_context(connect(f"ws://127.0.0.1:{port}/ws?matchId={match}&since=0"))

            clients = await asyncio.gather(*(listen(room) for _ in range(64)))
            isolated = await listen(other)

            async def send(i, text, match=room):
                return await api.post(f"/api/matches/{match}/chat",headers=headers[i],json={"text":text})

            path = f"/api/matches/{room}"
            stalled = asyncio.create_task(send(16,"stall"))
            await waiting.wait()
            start = time.monotonic()
            ball = (await api.post(path+"/simulate",headers=headers[17])).raise_for_status().json()
            assert all(json.loads(x)==ball for x in await asyncio.gather(*(ws.recv() for ws in clients)))
            elapsed = time.monotonic()-start
            assert elapsed < 1 and not stalled.done()
            late = (await stalled).raise_for_status().json()
            assert late["checked_by"] == "filter"  # the AI never answered, so the word filter decided
            assert all(json.loads(x)==late for x in await asyncio.gather(*(ws.recv() for ws in clients)))
            assert (await send(16,"threat fixture")).status_code == 422
            assert (await api.get(path+"/chat")).json()["messages"] == [late]
            print("64 ball deliveries during stalled moderation, max ms",round(elapsed*1000,2),
                  "stalled message shown after the timeout, threat blocked with 422")

            async def collect(ws):
                return [json.loads(await ws.recv()) for _ in range(65)]

            readers = [asyncio.create_task(collect(ws)) for ws in clients]
            start = time.monotonic()
            burst = await asyncio.gather(*(send(0,f"burst {n}") for n in range(64)))
            assert sorted(r.status_code for r in burst)==[200]*5+[429]*59
            assert len(calls)==7
            assert (await send(0,"cross-room",other)).status_code==429
            print("64 requests by one fan, 5 allowed, 59 limited, 5 provider calls")
            concurrent = await asyncio.gather(*(send(i,f"fan {i} message {n}")
                                                for i in range(1,13) for n in range(7)))
            for i in range(12):
                assert sorted(r.status_code for r in concurrent[i*7:i*7+7])==[200]*5+[429]*2
            assert len(calls)==67
            expected = sorted([r.json() for r in burst+concurrent if r.status_code==200],key=lambda m:m["id"])
            assert [m["id"] for m in expected]==list(range(2,67))
            streams = await asyncio.gather(*readers)
            assert all(messages==expected for messages in streams)
            assert (await api.get(path+"/chat?since=1&limit=100")).json()["messages"]==expected
            assert (await api.get(path+"/chat?since=61")).json()["messages"]==expected[60:]
            marker = (await send(15,"other room",other)).raise_for_status().json()
            assert json.loads(await isolated.recv())==marker
            end = (await send(16,"recovered")).raise_for_status().json()
            assert all(json.loads(x)==end for x in await asyncio.gather(*(ws.recv() for ws in clients)))
            print("12 fans x 7 concurrent sends, 60 allowed, 24 limited. 4160 ordered deliveries matched history.",
                  "Room isolation and recovery passed. Burst duration seconds",round(time.monotonic()-start,2))
    finally:
        server.should_exit = True
        await task
        sock.close()


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(run(folder))
