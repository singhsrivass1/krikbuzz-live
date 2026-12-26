"""Single-process live stream. Each socket has exactly one sender."""
import asyncio
import json
from collections import defaultdict
from contextlib import contextmanager

from anyio import CancelScope
from fastapi import WebSocket, WebSocketDisconnect

from .store import append_ball
from .chat import save


def head(db, match):
    with db.transaction() as conn:
        row = conn.execute("SELECT seq FROM matches WHERE id=?", (match,)).fetchone()
        return row["seq"] if row else None


def page(db, match, since, through):
    with db.transaction() as conn:
        return conn.execute(
            "SELECT seq,payload FROM balls WHERE match_id=? AND seq>? AND seq<=? ORDER BY seq LIMIT 128",
            (match, since, through),
        ).fetchall()


class Hub:
    def __init__(self, db):
        self.db = db
        self.enrich = None
        self.relay = self.wickets = None
        self.listeners = defaultdict(set)
        self.chat_writer = asyncio.Lock()
        self.writer = asyncio.Lock()
        self.readers = asyncio.Semaphore(8)

    async def deliver(self, match="demo"):
        return await self.commit(self.writer, append_ball, self.db, match)

    async def chat(self, match, user, ticket, text):
        return await self.commit(self.chat_writer, save, self.db, match, user, ticket, text)

    async def commit(self, lock, operation, *args):
        # A cancelled HTTP request must not leave a committed ball unpublished.
        async with lock:
            task = asyncio.create_task(asyncio.to_thread(operation, *args))
            try:
                event = await asyncio.shield(task)
            except asyncio.CancelledError:
                self.publish(await task)
                raise
            self.publish(event)
            return event

    def publish(self, event):
        if self.enrich and event.get("type") == "ball":
            self.enrich(event)
        if self.wickets is not None and event.get("wicket") and event["matchId"] == "demo" and not self.wickets.full():
            self.wickets.put_nowait(event)
        self.fanout(event)
        if self.relay:
            self.relay.broadcast(event)

    def fanout(self, event):
        payload = json.dumps(event)
        for queue in self.listeners.get(event["matchId"], ()):
            if queue.full():
                # Discard backlog and signal retry. The client resumes from its last applied seq.
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait((event.get("seq"), payload))

    @contextmanager
    def subscribe(self, match):
        queue = asyncio.Queue(maxsize=128)
        group = self.listeners[match]
        group.add(queue)
        try:
            yield queue
        finally:
            group.remove(queue)
            if not group:
                del self.listeners[match]

    async def send(self, ws, match, cursor, through, queue):
        while cursor < through:
            async with self.readers:
                rows = await asyncio.to_thread(page, self.db, match, cursor, through)
            if not rows:
                return 1013
            for row in rows:
                if row["seq"] != cursor + 1:
                    return 1013
                await asyncio.wait_for(ws.send_text(row["payload"]), 3)
                cursor += 1
        while True:
            item = await queue.get()
            if item is None:
                return 1013
            seq, payload = item
            if seq is None:  # chat has its own history cursor
                await asyncio.wait_for(ws.send_text(payload), 3)
                continue
            if seq <= cursor:
                continue
            if seq != cursor + 1:
                return 1013
            await asyncio.wait_for(ws.send_text(payload), 3)
            cursor = seq

    async def serve(self, ws: WebSocket, match, since):
        # Register before reading the high-water mark. Overlap is safe because send skips duplicates.
        with self.subscribe(match) as queue:
            async with self.readers:
                through = await asyncio.to_thread(head, self.db, match)
            await ws.accept()
            if through is None or since > through:
                await ws.close(code=1008)
                return

            async def watch_disconnect():
                while (await ws.receive())["type"] != "websocket.disconnect":
                    pass

            sender = asyncio.create_task(self.send(ws, match, since, through, queue))
            receiver = asyncio.create_task(watch_disconnect())
            try:
                await asyncio.wait([sender, receiver], return_when=asyncio.FIRST_COMPLETED)
                if not receiver.done():
                    await ws.close(code=sender.result())
            except TimeoutError:
                await ws.close(code=1013)
            except (WebSocketDisconnect, OSError):
                pass
            finally:
                sender.cancel()
                receiver.cancel()
                # A disconnect can cancel the ASGI scope while its two child tasks exit.
                with CancelScope(shield=True):
                    await asyncio.gather(sender, receiver, return_exceptions=True)
