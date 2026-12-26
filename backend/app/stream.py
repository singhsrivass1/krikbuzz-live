"""Single-process live stream. Each socket has exactly one sender."""
import asyncio
import json
import time
from collections import defaultdict
from contextlib import contextmanager

from anyio import CancelScope
from fastapi import WebSocket, WebSocketDisconnect

from .store import append_ball
from .chat import save
from .commentary import Commentary
from .history import History, newest_seq


class Hub:
    def __init__(self, db, histories=None):
        self.db = db
        self.histories = {} if histories is None else histories  # match -> History
        self.describe = Commentary().describe  # main.py gives the hub one that also knows the AI's lines
        self.sum_up = None
        self.relay = self.wickets = None
        self.listeners = defaultdict(set)
        self.chat_writer = asyncio.Lock()
        self.writer = asyncio.Lock()
        self.last_visit = time.monotonic()

    def idle(self, seconds):
        """True when no fan is connected and nobody has used the site for this long."""
        connected = self.listeners or (self.relay and self.relay.secondary.listeners)
        return not connected and time.monotonic() - self.last_visit > seconds

    async def history(self, match):
        """The balls of one match and its newest seq. KeyError for an unknown match."""
        if match not in self.histories:
            if await asyncio.to_thread(newest_seq, self.db, match) is None:
                raise KeyError(match)
            self.histories.setdefault(match, History(self.db, match))
        history = self.histories[match]
        return history, await history.catch_up()

    async def deliver(self, match="demo"):
        return await self.commit(self.writer, append_ball, self.db, match, None, self.describe)

    async def chat(self, match, user, ticket, text, checked_by):
        return await self.commit(self.chat_writer, save, self.db, match, user, ticket, text, checked_by)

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
        if self.sum_up and event.get("highlights"):  # only the last ball of an innings has these
            self.sum_up(event)
        if self.wickets is not None and event.get("wicket") and event["matchId"] == "demo" and not self.wickets.full():
            self.wickets.put_nowait(event)
        self.fanout(event)
        if self.relay:
            self.relay.broadcast(event)

    def fanout(self, event):
        payload = json.dumps(event)
        if event.get("type") == "ball" and event["matchId"] in self.histories:
            self.histories[event["matchId"]].add(event["seq"], payload)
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
        if cursor < through:
            async for page in self.histories[match].pages(cursor, through):
                for start in range(0, len(page), 50):
                    async with asyncio.timeout(10):
                        for text in page[start:start + 50]:
                            await ws.send_text(text)
                    await asyncio.sleep(0)  # live balls to other fans go first
                cursor += len(page)
            if cursor != through:
                return 1013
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
        """Missed balls first, then live ones. Without `since`, or with one that is still to come, live ones only."""
        # Register before reading the high-water mark. Overlap is safe because send skips duplicates.
        with self.subscribe(match) as queue:
            try:
                _, through = await self.history(match)
            except KeyError:
                through = None
            await ws.accept()
            if through is None:
                await ws.close(code=1008)
                return
            cursor = through if since is None else max(0, min(since, through))

            async def watch_disconnect():
                while (await ws.receive())["type"] != "websocket.disconnect":
                    pass

            sender = asyncio.create_task(self.send(ws, match, cursor, through, queue))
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
