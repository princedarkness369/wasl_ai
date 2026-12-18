"""Configuration settings for Wasl AI backend."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _resolve_path(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (BASE_DIR / p)


def normalize_database_url(raw_url: str) -> str:
    """Normalize Fly.io / Heroku postgres:// URLs for SQLAlchemy 2.0 + psycopg2."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


@dataclass(frozen=True)
class Settings:
    app_name: str = os.getenv("APP_NAME", "Wasl AI")
    app_env: str = os.getenv("APP_ENV", "development")
    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))

    cors_origins_raw: str = os.getenv("CORS_ORIGINS", "*")

    # PostgreSQL database created in pgAdmin ("wasel") or Fly.io Postgres
    database_url: str = normalize_database_url(
        os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg2://postgres:postgres@localhost:5432/wasel",
        )
    )
    auto_create_tables: bool = os.getenv("AUTO_CREATE_TABLES", "true").lower() == "true"
    seed_demo_data: bool = os.getenv("SEED_DEMO_DATA", "true").lower() == "true"

    # AI Pipeline
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    whisper_model: str = os.getenv("WHISPER_MODEL", "whisper-large-v3")

    # Security / RS256 Rx
    rx_private_key_path: Path = _resolve_path(
        os.getenv("RX_PRIVATE_KEY_PATH", "keys/rx_private.pem")
    )
    rx_public_key_path: Path = _resolve_path(
        os.getenv("RX_PUBLIC_KEY_PATH", "keys/rx_public.pem")
    )
    rx_token_ttl_hours: int = int(os.getenv("RX_TOKEN_TTL_HOURS", "72"))
    auth_secret_key: str = os.getenv(
        "AUTH_SECRET_KEY", "wasl-dev-auth-secret-change-in-production"
    )

    # Twilio
    twilio_account_sid: str = os.getenv("TWILIO_ACCOUNT_SID", "")
    twilio_auth_token: str = os.getenv("TWILIO_AUTH_TOKEN", "")
    twilio_from_number: str = os.getenv("TWILIO_FROM_NUMBER", "")
    twilio_whatsapp_from: str = os.getenv(
        "TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886"
    )

    # Artifacts
    artifacts_dir: Path = _resolve_path(os.getenv("ARTIFACTS_DIR", "data/artifacts"))
    model_dir: Path = BASE_DIR / "model"

    @property
    def cors_origins(self) -> list[str]:
        if self.cors_origins_raw.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins_raw.split(",") if o.strip()]


settings = Settings()
