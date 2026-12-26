import asyncio
import os
from collections import deque
import time
import httpx
from . import chat, insights, push, stats
from .relay import Relay
import logging
import re
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .auth import authenticated_user, create_user, issue_token, login, seed_admin, seed_demo_logins
from .config import Settings
from .db import Database
from .keepalive import keep_awake
from .limits import RateLimit
from .predictions import Prediction, leaderboard, my_predictions, submit
from .stream import Hub
from .store import get_matches, seed_demo

logger = logging.getLogger(__name__)

class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):
        value = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Invalid email address")
        return value

class SignupBody(LoginBody):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if not value.strip():
            raise ValueError("Name is required")
        return value.strip()

class NoteVisits:
    """Remembers when somebody last used the site. Render's health check and our own keep-awake
    visits don't count, so the match can pause when nobody is there."""
    def __init__(self, app, hub):
        self.app, self.hub = app, hub

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and scope["path"] != "/api/health":
            self.hub.last_visit = time.monotonic()
        await self.app(scope, receive, send)


class PageHeaders:
    """Browsers check for a newer page every time, and the page may only load our own scripts."""
    HEADERS = {"cache-control": "no-cache", "x-content-type-options": "nosniff", "referrer-policy": "same-origin",
               "content-security-policy": "default-src 'self'; connect-src 'self' ws: wss:; img-src 'self' data:; "
                                          "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; "
                                          "frame-ancestors 'none'"}

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message["headers"], *((name.encode(), value.encode())
                                                             for name, value in self.HEADERS.items())]
            await send(message)
        is_page = scope["type"] == "http" and not scope["path"].startswith(("/api", "/docs", "/openapi"))
        await self.app(scope, receive, send_with_headers if is_page else send)


class ProviderBudget:
    """Shared rolling limits for the single production worker."""
    def __init__(self):
        self.calls = deque()

    async def reserve(self, request):
        now = time.monotonic()
        while self.calls and self.calls[0] <= now - 86400:
            self.calls.popleft()
        if len(self.calls) >= 95 or sum(t > now - 60 for t in self.calls) >= 9:
            raise httpx.RequestError("Local model request budget exhausted", request=request)
        self.calls.append(now)


async def release_check(db, settings, client):
    """Optional private smoke check. No chat messages are persisted or broadcast."""
    try:
        account = await asyncio.to_thread(login, db, settings.admin_email, settings.admin_password)
        matches = await asyncio.to_thread(get_matches, db)
        seq = next(m["seq"] for m in matches if m["id"] == "demo")
        logger.warning("Release check postgres=%s admin=%s previous_seq=%d",
                       bool(db.pool), account["role"] == "admin", seq)
        for text, expected in (("Brilliant death bowling, what a yorker!", 200),
                               ("I will hurt you and your family after the game.", 422)):
            try:
                await chat.moderate(client, settings, text)
                actual = 200
            except HTTPException as error:
                actual = error.status_code
            logger.warning("Release check moderation expected=%d actual=%d", expected, actual)
    except Exception as error:
        logger.warning("Release check failed: %s", type(error).__name__)


def create_app(settings=None, *, moderation_transport=None):
    settings = settings or Settings.from_env()
    target_url = os.getenv("NEON_DATABASE_URL") if os.getenv("FREEZE_DB") != "1" else None
    db = Database(settings)
    source = db
    if target_url:
        from dataclasses import replace
        db = Database(replace(settings, database_url=target_url))
    hub = Hub(db)
    wrong_passwords = RateLimit(10, 300, "Too many wrong passwords. Try again in a few minutes.")
    extra_balls = RateLimit(60, 60, "Too many extra balls. Try again in a minute.")

    async def run_simulator():
        while True:
            await asyncio.sleep(settings.ball_interval)
            if settings.pause_minutes and hub.idle(settings.pause_minutes * 60):
                continue  # the next visitor starts the match again within one ball
            try:
                await hub.deliver()
            except Exception:
                logger.exception("Simulator delivery failed; retrying next tick")

    @asynccontextmanager
    async def lifespan(_):
        if target_url and os.getenv("COPY_FROZEN_DB") == "1":
            from .cutover import migrate
            await asyncio.to_thread(migrate, source, settings, target_url)
        await asyncio.to_thread(db.initialize)
        await asyncio.to_thread(seed_demo, db)
        await asyncio.to_thread(seed_admin, db, settings.admin_email, settings.admin_password)
        if settings.demo_logins:
            await asyncio.to_thread(seed_demo_logins, db)
        await hub.history("demo")  # load the stored balls before the first fan arrives
        app.state.ai = httpx.AsyncClient(transport=moderation_transport, timeout=4, trust_env=False,
            event_hooks={"request":[ProviderBudget().reserve]} if settings.production else None)
        app.state.editor = insights.Insights(db, settings, app.state.ai, hub.publish)
        # A short operator-specified expiry prevents repeated checks on later cold starts.
        until = os.getenv("RELEASE_CHECK_UNTIL", "")
        if settings.production and until.isascii() and until.isdigit() and len(until) <= 11 and 0 < int(until) - time.time() <= 900:
            await release_check(db, settings, app.state.ai)
        hub.enrich = app.state.editor.enqueue
        app.state.secret, app.state.public = await asyncio.to_thread(push.keypair, db)
        hub.wickets = asyncio.Queue(32)
        notifier = asyncio.create_task(push.dispatch(db, app.state.secret, hub.wickets))
        if hub_url := os.getenv("REDIS_URL"):
            Relay(hub_url, hub).start()
        worker = asyncio.create_task(app.state.editor.run())
        task = asyncio.create_task(run_simulator()) if settings.simulator_enabled and os.getenv("FREEZE_DB") != "1" else None
        awake = asyncio.create_task(keep_awake(settings.public_url)) if settings.production and settings.public_url else None
        try:
            yield
        finally:
            if awake:
                awake.cancel()
            hub.enrich = None
            if hub.relay:
                await hub.relay.close()
            notifier.cancel()
            await asyncio.gather(notifier, return_exceptions=True)
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            await app.state.ai.aclose()
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

            await asyncio.to_thread(db.close)

    app = FastAPI(title="Krikbuzz Live", version="0.1.0", lifespan=lifespan)
    if os.getenv("FREEZE_DB") == "1":
        from fastapi.responses import JSONResponse

        @app.middleware("http")
        async def read_only(request, call_next):
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                return JSONResponse({"detail": "Moving database. Retry shortly."}, status_code=503)
            return await call_next(request)

    app.add_middleware(NoteVisits, hub=hub)
    app.add_middleware(PageHeaders)
    app.state.db = db
    app.state.hub = hub
    bearer = HTTPBearer(auto_error=False)

    def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if credentials is None:
            raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
        return authenticated_user(db, settings.jwt_secret, credentials.credentials)

    @app.get("/api/push/key")
    def push_key():
        return {"key":app.state.public}

    @app.post("/api/push")
    def register_push(body: push.Subscription, user=Depends(current_user)):
        return push.subscribe(db,user["id"],body)

    @app.delete("/api/push/{identifier}")
    def cancel_push(identifier: str, user=Depends(current_user)):
        return push.remove(db,user["id"],identifier)

    @app.get("/api/clock")
    async def clock():
        return {"unix_ms": time.time_ns() // 1_000_000}

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/auth/signup")
    def signup(body: SignupBody):
        if chat.is_abusive(body.name):  # names are shown in the chat and on the leaderboard
            raise HTTPException(422, "Please choose another name")
        user = create_user(db, body.email, body.password, body.name)
        return {"token": issue_token(user, settings.jwt_secret), "user": user}

    @app.post("/api/auth/login")
    def signin(body: LoginBody):
        user = login(db, body.email, body.password, wrong_passwords)
        return {"token": issue_token(user, settings.jwt_secret), "user": user}

    @app.get("/api/matches")
    def matches():
        return get_matches(db)

    @app.get("/api/matches/{match_id}/balls")
    async def balls(match_id: str, since: int = Query(0, ge=0)):
        try:
            history, newest = await hub.history(match_id)
        except KeyError:
            raise HTTPException(404, "Match not found")

        async def body():
            """{"balls": [...]}, sent in pieces so a long history never holds up the live feed."""
            before = '{"balls":['
            async for page in history.pages(since, newest):
                yield before + ",".join(page)
                before = ","
            yield "]}" if before == "," else before + "]}"
        return StreamingResponse(body(), media_type="application/json")

    cards = {}  # match -> its newest scorecard, so a crowd that opens the page together shares one

    @app.get("/api/matches/{match_id}/scorecard")
    async def scorecard(match_id: str):
        try:
            _, newest = await hub.history(match_id)
        except KeyError:
            raise HTTPException(404, "Match not found")
        if match_id not in cards or cards[match_id]["seq"] < newest:
            story = await asyncio.to_thread(stats.read_story, db, match_id)
            cards[match_id] = stats.overview(story)
        return cards[match_id]

    @app.post("/api/matches/{match_id}/simulate")
    async def simulate(match_id: str, user=Depends(current_user)):
        if user["role"] != "admin":
            raise HTTPException(403, "Administrator access required")
        extra_balls.use(user["id"])
        try:
            return await hub.deliver(match_id)
        except KeyError:
            raise HTTPException(404, "Match not found")

    @app.post("/api/matches/{match_id}/predictions")
    def predict(match_id: str, body: Prediction, user=Depends(current_user)):
        if user["role"] != "fan":
            raise HTTPException(403, "Fan access required")
        try:
            return submit(db, match_id, user["id"], body)
        except KeyError:
            raise HTTPException(404, "Match not found")

    @app.get("/api/matches/{match_id}/predictions")
    def picks(match_id: str, user=Depends(current_user)):
        return {"predictions": my_predictions(db, match_id, user["id"])}

    @app.get("/api/matches/{match_id}/leaderboard")
    def standings(match_id: str):
        try:
            return leaderboard(db, match_id)
        except KeyError:
            raise HTTPException(404, "Match not found")

    @app.get("/api/matches/{match_id}/chat")
    def chat_history(match_id: str, since: int | None = Query(None, ge=0, le=2**63-1),
                     limit: int = Query(50, ge=1, le=100)):
        return chat.history(db, match_id, since, limit)

    @app.post("/api/matches/{match_id}/chat")
    async def send_chat(match_id: str, body: chat.Message, user=Depends(current_user)):
        ticket = await asyncio.to_thread(chat.reserve, db, match_id, user["id"])
        try:
            checked_by = await chat.moderate(app.state.ai, settings, body.text)
        except BaseException:
            await asyncio.to_thread(chat.release, db, ticket)
            raise
        return await hub.chat(match_id, user, ticket, body.text, checked_by)

    @app.post("/api/matches/{match_id}/ask")
    async def ask(match_id: str, body: insights.Question):
        return await app.state.editor.ask(match_id, body.question)

    @app.get("/api/matches/{match_id}/summaries")
    def summaries(match_id: str):
        return insights.recent_summaries(db, match_id)

    @app.get("/api/matches/{match_id}/insights")
    def enrichment(match_id: str, since: int = Query(0, ge=0, le=2**63-1),
                   limit: int = Query(100, ge=1, le=200)):
        return insights.history(db, match_id, since, limit)

    @app.websocket("/ws")
    async def stream(ws: WebSocket, matchId: str = Query(min_length=1, max_length=80),
                     since: int = Query(0, ge=0)):
        selected = hub.relay.choose() if hub.relay else hub
        await selected.serve(ws, matchId, since)

    from pathlib import Path
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "web", html=True), name="web")
    return app

app = create_app()
