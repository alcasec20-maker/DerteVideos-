"""Single source of truth for provider credentials — used by the API, every worker and every agent.

Resolution order per provider:
  1. key saved from Ajustes (Fernet-encrypted in `provider_credentials`, decrypted with the
     shared key from the data volume or DV_ENCRYPTION_KEY; old keys accepted and rotated);
  2. environment variable (and accepted aliases) passed by Docker from .env.
Values are normalised (spaces, CR from files edited on Windows/mobile, quotes, "Bearer ").
A stored key that cannot be decrypted is reported explicitly — it is never silently treated
as "not configured" — and the environment value is used if present.
Keys are never returned to the browser.
"""
from __future__ import annotations

import os

from .config import clean_env
from .db import Database, new_id, now_iso
from .security import SecretBox

# provider id -> (env var, human label, what it unlocks)
PROVIDERS = {
    "anthropic": ("ANTHROPIC_API_KEY", "Claude (Anthropic)", "Director, investigación, guion, storyboard, retención, análisis de mercado"),
    "elevenlabs": ("ELEVENLABS_API_KEY", "ElevenLabs", "Narración con marcas de tiempo por carácter"),
    "openai": ("OPENAI_API_KEY", "OpenAI", "Imágenes y miniaturas, visión, embeddings, transcripción, TTS alternativo"),
    "pexels": ("PEXELS_API_KEY", "Pexels (opcional)", "Vídeo y foto de stock con licencia Pexels"),
    "pixabay": ("PIXABAY_API_KEY", "Pixabay (principal)", "Vídeo 4K y foto de stock con licencia Pixabay"),
    "runway": ("RUNWAYML_API_SECRET", "Runway", "Generación de vídeo (imagen→vídeo)"),
    "envato": ("ENVATO_API_TOKEN", "Envato Market (token personal)", "Descarga de artículos comprados en Envato Market"),
    "youtube": ("YOUTUBE_API_KEY", "YouTube Data API", "Inteligencia de mercado: competencia, rendimiento de vídeos similares y seguimiento de vídeos publicados"),
    "wikimedia": ("", "Wikimedia Commons", "Imágenes y vídeo con licencia libre (sin clave)"),
    "internet_archive": ("", "Internet Archive", "Vídeo de dominio público / CC (sin clave)"),
}
KEYLESS = {"wikimedia", "internet_archive"}
ENV_ALIASES = {
    "anthropic": ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY"),
    "openai": ("OPENAI_API_KEY",),
    "runway": ("RUNWAYML_API_SECRET", "RUNWAY_API_KEY", "RUNWAYML_API_KEY"),
    "elevenlabs": ("ELEVENLABS_API_KEY", "XI_API_KEY"),
    "youtube": ("YOUTUBE_API_KEY", "GOOGLE_API_KEY"),
}


def sanitize(v: str | None) -> str:
    v = clean_env(v)
    if v.lower().startswith("bearer "):
        v = v[7:].strip()
    return "".join(v.split())          # keys never contain whitespace; strips pasted line breaks


def env_value(provider: str) -> tuple[str, str | None]:
    names = ENV_ALIASES.get(provider) or ((PROVIDERS.get(provider, ("",))[0],) if PROVIDERS.get(provider, ("",))[0] else ())
    for n in names:
        v = sanitize(os.environ.get(n))
        if v:
            return v, n
    return "", None


class Credentials:
    def __init__(self, db: Database, box: SecretBox, user_id: str | None):
        self.db, self.box, self.user_id = db, box, user_id
        self._cache: dict[str, tuple[str, dict]] = {}

    def _resolve(self, provider: str) -> tuple[str, dict]:
        if provider in self._cache:
            return self._cache[provider]
        info: dict = {"source": None, "stored": False, "stored_unreadable": False, "env_var": None}
        val = ""
        if self.user_id:
            row = self.db.one("SELECT id, token_ciphertext FROM provider_credentials WHERE user_id=? AND provider=? AND status='connected'",
                              (self.user_id, provider))
            if row:
                info["stored"] = True
                try:
                    val = sanitize(self.box.decrypt(row["token_ciphertext"]))
                    info["source"] = "guardada (cifrada)"
                    if val and not self.box.is_primary(row["token_ciphertext"]):     # rotate to the current key
                        self.db.execute("UPDATE provider_credentials SET token_ciphertext=?, updated_at=? WHERE id=?",
                                        (self.box.encrypt(val), now_iso(), row["id"]))
                except Exception:  # noqa: BLE001 — encrypted with a key this server no longer has
                    info["stored_unreadable"] = True
                    val = ""
        if not val:
            val, var = env_value(provider)
            if val:
                info["source"], info["env_var"] = "variable de entorno", var
        self._cache[provider] = (val, info)
        return val, info

    def get(self, provider: str) -> str:
        return self._resolve(provider)[0]

    def has(self, provider: str) -> bool:
        return provider in KEYLESS or bool(self.get(provider))

    def source(self, provider: str) -> str | None:
        if provider in KEYLESS:
            return "sin clave"
        return self._resolve(provider)[1]["source"]

    def info(self, provider: str) -> dict:
        if provider in KEYLESS:
            return {"configured": True, "source": "sin clave"}
        val, inf = self._resolve(provider)
        return {"configured": bool(val), **inf, "hint": f"…{val[-4:]}" if len(val) >= 12 else None}

    def set(self, provider: str, secret: str) -> None:
        if provider not in PROVIDERS or provider in KEYLESS:
            raise ValueError("proveedor desconocido o sin clave")
        secret = sanitize(secret)
        if len(secret) < 8:
            raise ValueError("Clave vacía o demasiado corta: no se guarda nada")     # never overwrite with blanks
        now = now_iso()
        ct = self.box.encrypt(secret)
        if self.db.one("SELECT 1 FROM provider_credentials WHERE user_id=? AND provider=?", (self.user_id, provider)):
            self.db.execute("UPDATE provider_credentials SET token_ciphertext=?, status='connected', updated_at=? WHERE user_id=? AND provider=?",
                            (ct, now, self.user_id, provider))
        else:
            self.db.insert("provider_credentials", {"id": new_id(), "user_id": self.user_id, "provider": provider, "scopes": "",
                                                    "token_ciphertext": ct, "expires_at": None, "status": "connected",
                                                    "created_at": now, "updated_at": now})
        assert sanitize(self.box.decrypt(ct)) == secret      # read-back check before reporting success
        self._cache.pop(provider, None)

    def revoke(self, provider: str) -> None:
        self.db.execute("DELETE FROM provider_credentials WHERE user_id=? AND provider=?", (self.user_id, provider))
        self._cache.pop(provider, None)
