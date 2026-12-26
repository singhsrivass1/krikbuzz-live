"""Fan out committed events to peer hubs. Replay always comes from the database."""
import asyncio
import json
import logging
from uuid import uuid4

from .stream import Hub


class Relay:
    channel = "krikbuzz:v1:demo"

    def __init__(self, url, primary):
        from redis.asyncio import Redis
        self.redis = Redis.from_url(url, socket_connect_timeout=2, socket_timeout=5)
        self.owner = uuid4().hex
        self.primary = primary
        self.secondary = Hub(primary.db, primary.histories)
        self.out = asyncio.Queue(128)
        self.ready = False
        self.turn = False
        self.tasks = []

    def choose(self):
        self.turn = not self.turn
        return self.secondary if self.ready and self.turn else self.primary

    def start(self):
        self.primary.relay = self
        self.tasks = [asyncio.create_task(self.listen()), asyncio.create_task(self.send())]

    def broadcast(self, event):
        if self.out.full():
            self.disconnect()
        else:
            self.out.put_nowait(event)

    def disconnect(self):
        self.ready = False
        for queues in self.secondary.listeners.values():
            for q in queues:
                while not q.empty():
                    q.get_nowait()
                q.put_nowait(None)

    async def send(self):
        while True:
            event = await self.out.get()
            try:
                await self.redis.publish(self.channel, json.dumps([self.owner, event]))
            except Exception:
                self.disconnect()
                logging.warning("Redis publish unavailable, using local fan-out")
            finally:
                self.out.task_done()

    async def listen(self):
        while True:
            try:
                async with self.redis.pubsub() as sub:
                    await sub.subscribe(self.channel)
                    while True:
                        msg = await sub.get_message(timeout=3)
                        if msg is None:
                            await sub.ping()
                            continue
                        if msg["type"] == "subscribe":
                            self.ready = True
                            logging.getLogger("uvicorn.error").info("Redis relay subscribed")
                        elif msg["type"] == "message":
                            owner, event = json.loads(msg["data"])
                            if owner != self.owner:
                                self.primary.fanout(event)
                            self.secondary.fanout(event)
                            self.ready = True
            except Exception:
                self.disconnect()
                logging.warning("Redis subscription lost, retrying")
                await asyncio.sleep(2)

    async def close(self):
        self.primary.relay = None
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.redis.aclose()
