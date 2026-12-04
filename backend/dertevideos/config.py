"""Runtime configuration loaded from environment variables.

Every secret comes from the environment (see .env.example). Nothing here has a
usable default for production secrets: if DV_SECRET_KEY is missing in
production mode the app refuses to start.
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    env: str = "development"
    data_dir: Path = Path("./data")
    database_path: Path = Path("./data/dertevideos.sqlite3")
    secret_key: str = ""
    encryption_key: str = ""  # Fernet key for third-party tokens
    jwt_ttl_seconds: int = 60 * 60 * 12
    max_upload_bytes: int = 4 * 1024 * 1024 * 1024  # 4 GiB
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    ffmpeg_preset: str = "veryfast"
    ffmpeg_threads: int = 0
    worker_lease_seconds: int = 600
    anthropic_api_key: str = ""
    claude_model: str = "claude-sonnet-5-5"
    openai_api_key: str = ""
    openai_tts_model: str = "gpt-4o-mini-tts"
    subtitle_font: str = "Inter"
    allow_registration: bool = True
    price_table: dict = field(default_factory=dict)

    @property
    def storage_dir(self) -> Path:
        return self.data_dir / "storage"

    @property
    def work_dir(self) -> Path:
        return self.data_dir / "work"


def load_settings() -> Settings:
    env = os.environ.get("DV_ENV", "development")
    data_dir = Path(os.environ.get("DV_DATA_DIR", "./data")).resolve()
    secret = os.environ.get("DV_SECRET_KEY", "")
    if not secret:
        if env == "production":
            raise RuntimeError("DV_SECRET_KEY must be set in production")
        secret = secrets.token_urlsafe(48)  # ephemeral dev key: sessions die on restart
    enc = os.environ.get("DV_ENCRYPTION_KEY", "")
    if not enc and env == "production":
        raise RuntimeError("DV_ENCRYPTION_KEY must be set in production")
    return Settings(
        env=env,
        data_dir=data_dir,
        database_path=Path(os.environ.get("DV_DATABASE_PATH", str(data_dir / "dertevideos.sqlite3"))),
        secret_key=secret,
        encryption_key=enc,
        jwt_ttl_seconds=int(os.environ.get("DV_JWT_TTL_SECONDS", 60 * 60 * 12)),
        max_upload_bytes=int(os.environ.get("DV_MAX_UPLOAD_BYTES", 4 * 1024**3)),
        ffmpeg_bin=os.environ.get("DV_FFMPEG_BIN", "ffmpeg"),
        ffprobe_bin=os.environ.get("DV_FFPROBE_BIN", "ffprobe"),
        ffmpeg_preset=os.environ.get("DV_FFMPEG_PRESET", "veryfast"),
        ffmpeg_threads=int(os.environ.get("DV_FFMPEG_THREADS", 0)),
        worker_lease_seconds=int(os.environ.get("DV_WORKER_LEASE_SECONDS", 600)),
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
        claude_model=os.environ.get("DV_CLAUDE_MODEL", "claude-sonnet-5-5"),
        openai_api_key=os.environ.get("OPENAI_API_KEY", ""),
        openai_tts_model=os.environ.get("DV_OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
        subtitle_font=os.environ.get("DV_SUBTITLE_FONT", "Inter"),
        allow_registration=_bool("DV_ALLOW_REGISTRATION", True),
    )
