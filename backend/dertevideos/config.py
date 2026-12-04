"""Runtime configuration loaded from environment variables.

Secrets: DV_SECRET_KEY (sessions) and DV_ENCRYPTION_KEY (third-party API keys at rest)
come from the environment when set. When they are not, a random key is generated ONCE and
persisted in the data volume (<data>/keys, mode 0600), so the API and every worker share the
same keys and survive restarts/updates. Previously used derived keys are kept as decryption
fallbacks so no stored credential becomes unreadable.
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
    encryption_fallbacks: tuple = ()   # older keys accepted for decryption only (rotated on read)
    key_sources: dict = field(default_factory=dict)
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


def _persisted_key(path: Path, make) -> str:
    """Read a key file, creating it atomically on first use (safe when API and workers start together)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        for _ in range(50):                       # another process may be writing it right now
            v = path.read_text().strip()
            if v:
                return v
            import time
            time.sleep(0.1)
        raise RuntimeError(f"Archivo de clave vacío: {path}")
    v = make()
    with os.fdopen(fd, "w") as f:
        f.write(v)
    return v


def _legacy_fernet(secret: str) -> str:
    import base64
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return base64.urlsafe_b64encode(HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"dertevideos-dev")
                                    .derive(secret.encode())).decode()


def clean_env(v: str | None) -> str:
    """Normalise a value coming from .env/docker: whitespace, CR (files edited on Windows/mobile), quotes."""
    v = (v or "").strip().replace("\r", "")
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    return v


def load_settings() -> Settings:
    _load_env_file()
    env = clean_env(os.environ.get("DV_ENV", "development")) or "development"
    data_dir = Path(os.environ.get("DV_DATA_DIR", "./data")).resolve()
    keys_dir = data_dir / "keys"
    sources = {}
    secret = clean_env(os.environ.get("DV_SECRET_KEY"))
    sources["secret_key"] = "entorno (DV_SECRET_KEY)" if secret else "archivo persistente (volumen de datos)"
    if not secret:
        secret = _persisted_key(keys_dir / "secret.key", lambda: secrets.token_urlsafe(48))
    from cryptography.fernet import Fernet
    enc_env = clean_env(os.environ.get("DV_ENCRYPTION_KEY"))
    file_key = keys_dir / "encryption.key"
    fallbacks = []
    if enc_env:
        enc = enc_env
        sources["encryption_key"] = "entorno (DV_ENCRYPTION_KEY)"
        if file_key.exists():
            fallbacks.append(file_key.read_text().strip())
    else:
        enc = _persisted_key(file_key, lambda: Fernet.generate_key().decode())
        sources["encryption_key"] = "archivo persistente (volumen de datos)"
    # Builds without DV_ENCRYPTION_KEY derived the key from DV_SECRET_KEY: keep it readable.
    if clean_env(os.environ.get("DV_SECRET_KEY")):
        fallbacks.append(_legacy_fernet(clean_env(os.environ.get("DV_SECRET_KEY"))))
    fallbacks = tuple(f for f in dict.fromkeys(fallbacks) if f and f != enc)
    return Settings(
        env=env,
        data_dir=data_dir,
        database_path=Path(os.environ.get("DV_DATABASE_PATH", str(data_dir / "dertevideos.sqlite3"))),
        secret_key=secret,
        encryption_key=enc,
        encryption_fallbacks=fallbacks,
        key_sources=sources,
        jwt_ttl_seconds=int(os.environ.get("DV_JWT_TTL_SECONDS", 60 * 60 * 12)),
        max_upload_bytes=int(os.environ.get("DV_MAX_UPLOAD_BYTES", 4 * 1024**3)),
        ffmpeg_bin=os.environ.get("DV_FFMPEG_BIN", "ffmpeg"),
        ffprobe_bin=os.environ.get("DV_FFPROBE_BIN", "ffprobe"),
        ffmpeg_preset=os.environ.get("DV_FFMPEG_PRESET", "veryfast"),
        ffmpeg_threads=int(os.environ.get("DV_FFMPEG_THREADS", 0)),
        worker_lease_seconds=int(os.environ.get("DV_WORKER_LEASE_SECONDS", 600)),
        anthropic_api_key=clean_env(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_API_KEY")),
        claude_model=os.environ.get("DV_CLAUDE_MODEL", "claude-sonnet-5-5"),
        openai_api_key=clean_env(os.environ.get("OPENAI_API_KEY")),
        openai_tts_model=os.environ.get("DV_OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
        subtitle_font=os.environ.get("DV_SUBTITLE_FONT", "Inter"),
        allow_registration=_bool("DV_ALLOW_REGISTRATION", True),
    )


def _load_env_file() -> None:
    """Optional DV_ENV_FILE: read a mounted .env without overriding variables Docker already set."""
    p = os.environ.get("DV_ENV_FILE")
    if not p or not Path(p).is_file():
        return
    for line in Path(p).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip().removeprefix("export ").strip()
        v = v.strip()
        if v and v[0] not in "\"'" and " #" in v:
            v = v.split(" #", 1)[0]
        if k and k not in os.environ:
            os.environ[k] = clean_env(v)
