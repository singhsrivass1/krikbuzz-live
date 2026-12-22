import os
import secrets
from dataclasses import dataclass, field

@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    sqlite_path: str = "krikbuzz.sqlite3"
    jwt_secret: str = field(default_factory=lambda: secrets.token_hex(32))
    production: bool = False
    simulator_enabled: bool = True
    ball_interval: float = 2.5
    groq_key: str = field(default="", repr=False)
    insight_model: str = "llama-3.3-70b-versatile"
    moderation_model: str = "llama-3.3-70b-versatile"
    admin_email: str = ""
    admin_password: str = ""

    @classmethod
    def from_env(cls):
        # dotenv is optional in the locally preinstalled test environment.
        try:
            from dotenv import load_dotenv
            load_dotenv()
        except ImportError:
            pass
        production = os.getenv("APP_ENV", "development") == "production"
        secret = os.getenv("JWT_SECRET", "")
        database_url = os.getenv("DATABASE_URL", "")
        if production and (len(secret) < 32 or not database_url):
            raise RuntimeError("Production requires DATABASE_URL and JWT_SECRET (at least 32 characters)")
        interval = float(os.getenv("BALL_INTERVAL_SECONDS", "2.5"))
        if not 0.1 <= interval <= 3:
            raise ValueError("BALL_INTERVAL_SECONDS must be between 0.1 and 3")
        return cls(database_url=database_url, sqlite_path=os.getenv("SQLITE_PATH", "krikbuzz.sqlite3"),
                   jwt_secret=secret or secrets.token_hex(32), production=production,
                   simulator_enabled=os.getenv("SIMULATOR_ENABLED", "true").lower() == "true",
                   ball_interval=interval, admin_email=os.getenv("ADMIN_EMAIL", ""),
                   groq_key=os.getenv("GROQ_API_KEY", ""),
                   insight_model=os.getenv("INSIGHT_MODEL", cls.insight_model),
                   moderation_model=os.getenv("MODERATION_MODEL", cls.moderation_model),
                   admin_password=os.getenv("ADMIN_PASSWORD", ""))
