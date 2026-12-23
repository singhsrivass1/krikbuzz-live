"""Run the external probe logic against an isolated test server, never a public host."""
import asyncio
import os
import socket
import tempfile
import uvicorn

from app.main import create_app
from app.config import Settings
from tests.public_probe import verify


async def run():
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        app = create_app(Settings(database_url=os.getenv("TEST_POSTGRES_URL",""),
                                  sqlite_path=tmp+"/db", ball_interval=.22))
        server = uvicorn.Server(uvicorn.Config(app,log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(20):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Startup failed")
                    await asyncio.sleep(.05)
            await verify(f"http://127.0.0.1:{sock.getsockname()[1]}",local=True)
        finally:
            server.should_exit=True
            await task


if __name__=="__main__":
    asyncio.run(run())
