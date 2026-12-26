"""An AI that hangs must never delay a ball. 64 fans watch while the first AI calls get no answer."""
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
from tests.fake_ai import says

FANS = 64


async def run(folder):
    hanging, calls = asyncio.Event(), []

    async def ai(request):
        calls.append(request)
        if len(calls) <= 2:  # one call for new commentary, one for the first innings
            hanging.set()
            await asyncio.sleep(30)
        return says({"picks": [0, 2, 1]})

    settings = Settings(sqlite_path=folder + "/db", database_url=os.getenv("TEST_POSTGRES_URL", ""),
                        groq_key="fixture", simulator_enabled=False)
    app = create_app(settings, ai_transport=httpx.MockTransport(ai))
    db, match = app.state.db, uuid4().hex
    db.initialize()
    with db.transaction(write=True) as conn:
        conn.execute("INSERT INTO matches(id,state) VALUES (?,?)", (match, json.dumps(initial_state())))
        conn.execute("INSERT INTO users VALUES (?,?,?,?,?)", (match, match + "@example.test", "Admin", "unused", "admin"))
    admin = {"Authorization": "Bearer " + issue_token({"id": match}, settings.jwt_secret)}
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="websockets-sansio"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(60), AsyncExitStack() as stack:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("The server did not start")
                await asyncio.sleep(0.01)
            api = await stack.enter_async_context(httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False))
            fans = await asyncio.gather(*(stack.enter_async_context(
                connect(f"ws://127.0.0.1:{port}/ws?matchId={match}&since=0")) for _ in range(FANS)))
            writing = asyncio.create_task(app.state.commentary.write_more())
            await hanging.wait()

            async def bowl(count):
                """`count` wickets. Every fan must get every ball at once. Returns the last ball and the slowest round trip."""
                slowest = 0
                for _ in range(count):
                    started = time.monotonic()
                    with patch("app.store.sample_delivery", return_value={"wicket": True}):
                        ball = (await api.post(f"/api/matches/{match}/simulate", headers=admin)).raise_for_status().json()
                    received = await asyncio.gather(*(fan.recv() for fan in fans))
                    slowest = max(slowest, time.monotonic() - started)
                    assert ball["commentary"] and all(json.loads(text) == ball for text in received)
                return ball, slowest

            first, slowest = await bowl(10)  # the innings ends, and the AI call for its highlights hangs as well
            _, later = await bowl(5)
            assert max(slowest, later) < 1 and len(calls) == 2
            print(f"ok  {15 * FANS} balls received while two AI calls were hanging, slowest round trip {1000 * max(slowest, later):.0f} ms")

            await app.state.editor.innings.join()  # it gives up after 10 seconds
            app.state.ai.resting.clear()  # as if a minute had passed
            stored = (await api.get(f"/api/matches/{match}/summaries")).json()["summaries"]
            assert [item["summary_source"] for item in stored] == ["fallback"] and stored[0]["summary"] == first["summary"]
            print("ok  the first innings keeps its standard highlights:", stored[0]["summary"])

            last, _ = await bowl(5)
            messages = [json.loads(text) for text in await asyncio.gather(*(fan.recv() for fan in fans))]
            assert all(message == messages[0] for message in messages) and messages[0]["type"] == "summary"
            assert messages[0]["summary"] == [last["highlights"][n] for n in (0, 2, 1)]
            assert (await api.get(f"/api/matches/{match}/summaries")).json()["summaries"][0] == messages[0]
            print(f"ok  when the AI is back, all {FANS} fans get its highlights:", messages[0]["summary"])
            writing.cancel()
    finally:
        server.should_exit = True
        await task
        sock.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        asyncio.run(run(folder))
