"""The web server: accounts, the routes of the API, and the jobs that run in the background."""
import asyncio
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Response, WebSocket
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import chat, commentary, insights, push, stats
from .ai import AI
from .auth import authenticated_user, create_user, issue_token, login, seed_admin, seed_demo_logins
from .config import Settings
from .db import Database
from .keepalive import keep_awake
from .limits import RateLimit
from .page import PageFiles
from .predictions import Prediction, leaderboard, my_predictions, submit
from .relay import Relay
from .store import get_matches, seed_demo
from .stream import Hub

logger = logging.getLogger(__name__)
TOPICS = ["Match", "Accounts", "Predictions", "Chat", "Ask the match", "Wicket alerts", "Server"]  # the order in /docs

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


def create_app(settings=None, *, ai_transport=None):  # tests bring their own AI
    settings = settings or Settings.from_env()
    target_url = os.getenv("NEON_DATABASE_URL") if os.getenv("FREEZE_DB") != "1" else None
    db = Database(settings)
    source = db
    if target_url:
        from dataclasses import replace
        db = Database(replace(settings, database_url=target_url))
    hub = Hub(db)
    stories = stats.Stories(db, hub)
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
        web = httpx.AsyncClient(transport=ai_transport, timeout=60, trust_env=False, limits=httpx.Limits(keepalive_expiry=120))
        app.state.ai = AI(settings.groq_key, web)
        app.state.editor = insights.Insights(db, app.state.ai, stories, hub.publish)
        app.state.commentary = commentary.Commentary(db, app.state.ai)
        await asyncio.to_thread(app.state.commentary.load)
        hub.describe, hub.sum_up = app.state.commentary.describe, app.state.editor.innings_over
        app.state.secret, app.state.public = await asyncio.to_thread(push.keypair, db)
        hub.wickets = asyncio.Queue(32)
        notifier = asyncio.create_task(push.dispatch(db, app.state.secret, hub.wickets))
        if hub_url := os.getenv("REDIS_URL"):
            Relay(hub_url, hub).start()
        worker = asyncio.create_task(app.state.editor.run())
        task = asyncio.create_task(run_simulator()) if settings.simulator_enabled and os.getenv("FREEZE_DB") != "1" else None
        writer = asyncio.create_task(app.state.commentary.keep_writing()) if task and settings.groq_key else None
        awake = asyncio.create_task(keep_awake(settings.public_url)) if settings.production and settings.public_url else None
        try:
            yield
        finally:
            for extra in (awake, writer):
                if extra:
                    extra.cancel()
            hub.sum_up = None
            if hub.relay:
                await hub.relay.close()
            notifier.cancel()
            await asyncio.gather(notifier, return_exceptions=True)
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            await web.aclose()
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

            await asyncio.to_thread(db.close)

    app = FastAPI(title="Krikbuzz Live", version="1.0.0", lifespan=lifespan, openapi_tags=[{"name": name} for name in TOPICS],
                  description="The demo match has the id `demo`. Live balls come over the WebSocket `/ws?matchId=demo&since=<seq>`: "
                              "first every ball after `seq`, then the live ones. The test logins are in the README.")
    if os.getenv("FREEZE_DB") == "1":
        from fastapi.responses import JSONResponse

        @app.middleware("http")
        async def read_only(request, call_next):
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                return JSONResponse({"detail": "Moving database. Retry shortly."}, status_code=503)
            return await call_next(request)

    app.add_middleware(NoteVisits, hub=hub)
    app.add_middleware(PageFiles, folder=Path(__file__).resolve().parent.parent / "web")
    app.state.db = db
    app.state.hub = hub
    bearer = HTTPBearer(auto_error=False)

    def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if credentials is None:
            raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
        return authenticated_user(db, settings.jwt_secret, credentials.credentials)

    @app.get("/api/push/key", tags=["Wicket alerts"])
    def push_key():
        return {"key":app.state.public}

    @app.post("/api/push", tags=["Wicket alerts"])
    def register_push(body: push.Subscription, user=Depends(current_user)):
        return push.subscribe(db,user["id"],body)

    @app.delete("/api/push/{identifier}", tags=["Wicket alerts"])
    def cancel_push(identifier: str, user=Depends(current_user)):
        return push.remove(db,user["id"],identifier)

    @app.get("/api/clock", tags=["Server"])
    async def clock():
        return {"unix_ms": time.time_ns() // 1_000_000}

    @app.get("/api/health", tags=["Server"])
    def health():
        return {"status": "ok"}

    @app.post("/api/auth/signup", tags=["Accounts"])
    def signup(body: SignupBody):
        """A new fan. Send the token as `Authorization: Bearer <token>`."""
        if chat.is_abusive(body.name):  # names are shown in the chat and on the leaderboard
            raise HTTPException(422, "Please choose another name.")
        user = create_user(db, body.email, body.password, body.name)
        return {"token": issue_token(user, settings.jwt_secret), "user": user}

    @app.post("/api/auth/login", tags=["Accounts"])
    def signin(body: LoginBody):
        """The same reply as at sign-up. 429 after ten wrong passwords in five minutes."""
        user = login(db, body.email, body.password, wrong_passwords)
        return {"token": issue_token(user, settings.jwt_secret), "user": user}

    @app.get("/api/matches", tags=["Match"])
    def matches():
        """The scoreboard, the newest `seq`, and the next over that is open for predictions."""
        return get_matches(db)

    @app.get("/api/matches/{match_id}/balls", tags=["Match"])
    async def balls(match_id: str, since: int = Query(0, ge=0)):
        """Every ball after `since`, in order. 0 returns the whole history."""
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

    @app.get("/api/matches/{match_id}/scorecard", tags=["Match"])
    async def scorecard(match_id: str):
        """All that the page needs to start: both innings, the last highlights, the leaderboard and the last 40 balls."""
        return Response((await stories.get(match_id)).scorecard, media_type="application/json")

    @app.post("/api/matches/{match_id}/simulate", tags=["Match"])
    async def simulate(match_id: str, user=Depends(current_user)):
        """Admins only: bowls one ball now."""
        if user["role"] != "admin":
            raise HTTPException(403, "Administrator access required")
        extra_balls.use(user["id"])
        try:
            return await hub.deliver(match_id)
        except KeyError:
            raise HTTPException(404, "Match not found")

    @app.post("/api/matches/{match_id}/predictions", tags=["Predictions"])
    def predict(match_id: str, body: Prediction, user=Depends(current_user)):
        """Runs in the next over. `over` counts from 0, as in every ball. 409 when it is locked or already picked."""
        if user["role"] != "fan":
            raise HTTPException(403, "Fan access required")
        try:
            return submit(db, match_id, user["id"], body)
        except KeyError:
            raise HTTPException(404, "Match not found")

    @app.get("/api/matches/{match_id}/predictions", tags=["Predictions"])
    def picks(match_id: str, user=Depends(current_user)):
        """Your own newest predictions and their points."""
        return {"predictions": my_predictions(db, match_id, user["id"])}

    @app.get("/api/matches/{match_id}/leaderboard", tags=["Predictions"])
    def standings(match_id: str):
        """Points in the current match. Until its first points, the final table of the match before."""
        try:
            return leaderboard(db, match_id)
        except KeyError:
            raise HTTPException(404, "Match not found")

    @app.get("/api/matches/{match_id}/chat", tags=["Chat"])
    def chat_history(match_id: str, since: int | None = Query(None, ge=0, le=2**63-1),
                     limit: int = Query(50, ge=1, le=100)):
        return chat.history(db, match_id, since, limit)

    @app.post("/api/matches/{match_id}/chat", tags=["Chat"])
    async def send_chat(match_id: str, body: chat.Message, user=Depends(current_user)):
        """Five messages in ten seconds, then 429. Abuse is blocked with a 422."""
        ticket = await asyncio.to_thread(chat.reserve, db, match_id, user["id"])
        try:
            checked_by = await chat.moderate(app.state.ai, body.text)
        except BaseException:
            await asyncio.to_thread(chat.release, db, ticket)
            raise
        return await hub.chat(match_id, user, ticket, body.text, checked_by)

    @app.post("/api/matches/{match_id}/ask", tags=["Ask the match"])
    async def ask(match_id: str, body: insights.Question):
        """An answer from the stored balls, or a refusal when they don't have it."""
        return await app.state.editor.ask(match_id, body.question)

    @app.get("/api/matches/{match_id}/summaries", tags=["Match"])
    def summaries(match_id: str):
        """Three highlights for each of the last innings, newest first."""
        return insights.recent_summaries(db, match_id)

    @app.websocket("/ws")
    async def stream(ws: WebSocket, matchId: str = Query(min_length=1, max_length=80),
                     since: int = Query(0, ge=0)):
        selected = hub.relay.choose() if hub.relay else hub
        await selected.serve(ws, matchId, since)

    return app

app = create_app()
