"""Two independent ASGI instances share Postgres and Redis. Push transport is intercepted."""
import asyncio
import base64
import json
import os
import socket
from unittest.mock import patch
from uuid import uuid4
import uvicorn
from websockets.asyncio.client import connect
from app.main import create_app
from app.config import Settings
from app.cricket import initial_state
from app.push import keypair, send, Subscription


async def main():
    settings=Settings(database_url=os.environ["TEST_POSTGRES_URL"], simulator_enabled=False)
    apps=[create_app(settings) for _ in range(2)]
    servers=[]
    match=uuid4().hex
    try:
        for app in apps:
            sock=socket.socket()
            sock.bind(("127.0.0.1",0))
            server=uvicorn.Server(uvicorn.Config(app,log_level="warning"))
            task=asyncio.create_task(server.serve(sockets=[sock]))
            servers.append((server,task,sock))
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Server stopped")
                await asyncio.sleep(.05)
        db=apps[0].state.db
        with db.transaction(write=True) as c:
            c.execute("INSERT INTO matches(id,state) VALUES (?,?)",(match,json.dumps(initial_state())))
        await asyncio.sleep(6)  # Stay subscribed across the five-second socket timeout.
        def ws(i,seq):
            return connect(f"ws://127.0.0.1:{servers[i][2].getsockname()[1]}/ws?matchId={match}&since={seq}")
        async with ws(1,0) as remote, ws(0,0) as local:
            for i in range(4):
                event=await apps[i%2].state.hub.deliver(match)
                for client in [local,remote]:
                    assert json.loads(await asyncio.wait_for(client.recv(),2))==event
        async with ws(1,2) as remote:
            for seq in [3,4]:
                assert json.loads(await remote.recv())["seq"]==seq
        print("Two servers: bidirectional Redis fan-out and ordered replay passed")
        secret,key=keypair(db)
        sub=Subscription(endpoint="https://fcm.googleapis.com/fcm/send/test",
            keys={"p256dh":key,"auth":base64.urlsafe_b64encode(os.urandom(16)).decode()})
        sub.validate_push()
        with patch("requests.sessions.Session.request") as req:
            req.return_value.status_code=201
            send(db,secret,{"subscription":sub.model_dump_json()},"wicket")
            assert req.called and b"wicket" not in req.call_args.kwargs["data"]
        print("VAPID signing and encrypted push with intercepted HTTP passed")
    finally:
        for server,task,sock in reversed(servers):
            server.should_exit=True
            await task
            sock.close()


if __name__=="__main__":
    asyncio.run(asyncio.wait_for(main(),45))
