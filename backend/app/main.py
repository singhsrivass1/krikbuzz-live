import asyncio
import logging
import re
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .auth import authenticated_user, create_user, issue_token, login, seed_admin
from .config import Settings
from .db import Database
from .predictions import Prediction, leaderboard, submit
from .stream import Hub
from .store import get_balls, get_matches, seed_demo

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

def create_app(settings=None):
    settings = settings or Settings.from_env()
    db = Database(settings)
    hub = Hub(db)

    async def run_simulator():
        while True:
            await asyncio.sleep(settings.ball_interval)
            try:
                await hub.deliver()
            except Exception:
                logger.exception("Simulator delivery failed; retrying next tick")

    @asynccontextmanager
    async def lifespan(_):
        await asyncio.to_thread(db.initialize)
        await asyncio.to_thread(seed_demo, db)
        await asyncio.to_thread(seed_admin, db, settings.admin_email, settings.admin_password)
        task = asyncio.create_task(run_simulator()) if settings.simulator_enabled else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(title="Krikbuzz Live", version="0.1.0", lifespan=lifespan)
    app.state.db = db
    bearer = HTTPBearer(auto_error=False)

    def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if credentials is None:
            raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
        return authenticated_user(db, settings.jwt_secret, credentials.credentials)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/auth/signup")
    def signup(body: SignupBody):
        user = create_user(db, body.email, body.password, body.name)
        return {"token": issue_token(user, settings.jwt_secret), "user": user}

    @app.post("/api/auth/login")
    def signin(body: LoginBody):
        user = login(db, body.email, body.password)
        return {"token": issue_token(user, settings.jwt_secret), "user": user}

    @app.get("/api/matches")
    def matches():
        return get_matches(db)

    @app.get("/api/matches/{match_id}/balls")
    def balls(match_id: str, since: int = Query(0, ge=0)):
        try:
            return {"balls": get_balls(db, match_id, since)}
        except KeyError:
            raise HTTPException(404, "Match not found")

    @app.post("/api/matches/{match_id}/simulate")
    async def simulate(match_id: str, user=Depends(current_user)):
        if user["role"] != "admin":
            raise HTTPException(403, "Administrator access required")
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

    @app.get("/api/matches/{match_id}/leaderboard")
    def standings(match_id: str):
        try:
            return leaderboard(db, match_id)
        except KeyError:
            raise HTTPException(404, "Match not found")

    @app.websocket("/ws")
    async def stream(ws: WebSocket, matchId: str = Query(min_length=1, max_length=80),
                     since: int = Query(0, ge=0)):
        await hub.serve(ws, matchId, since)

    return app

app = create_app()
