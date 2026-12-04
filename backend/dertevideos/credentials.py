"""Provider credential resolution: per-user encrypted store first, then env.

Keys entered in the UI are encrypted with Fernet (DV_ENCRYPTION_KEY) in
`provider_credentials`; they are never returned to the browser in clear text.
"""
from __future__ import annotations

import os

from .db import Database, new_id, now_iso
from .security import SecretBox

# provider id -> (env var, human label, what it unlocks)
PROVIDERS = {
    "anthropic": ("ANTHROPIC_API_KEY", "Claude (Anthropic)", "Director, investigación, guion, storyboard, retención"),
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


class Credentials:
    def __init__(self, db: Database, box: SecretBox, user_id: str | None):
        self.db, self.box, self.user_id = db, box, user_id
        self._cache: dict[str, str] = {}

    def get(self, provider: str) -> str:
        if provider in self._cache:
            return self._cache[provider]
        val = ""
        if self.user_id:
            row = self.db.one("SELECT token_ciphertext FROM provider_credentials WHERE user_id=? AND provider=? AND status='connected'",
                              (self.user_id, provider))
            if row:
                try:
                    val = self.box.decrypt(row["token_ciphertext"])
                except Exception:  # noqa: BLE001 - key rotated or corrupt
                    val = ""
        if not val:
            env = PROVIDERS.get(provider, ("",))[0]
            val = os.environ.get(env, "") if env else ""
        self._cache[provider] = val
        return val

    def has(self, provider: str) -> bool:
        return provider in KEYLESS or bool(self.get(provider))

    def source(self, provider: str) -> str | None:
        if provider in KEYLESS:
            return "sin clave"
        if self.user_id and self.db.one("SELECT 1 FROM provider_credentials WHERE user_id=? AND provider=? AND status='connected'",
                                        (self.user_id, provider)):
            return "guardada (cifrada)"
        env = PROVIDERS.get(provider, ("",))[0]
        return "variable de entorno" if env and os.environ.get(env) else None

    def set(self, provider: str, secret: str) -> None:
        if provider not in PROVIDERS or provider in KEYLESS:
            raise ValueError("proveedor desconocido o sin clave")
        now = now_iso()
        ct = self.box.encrypt(secret.strip())
        if self.db.one("SELECT 1 FROM provider_credentials WHERE user_id=? AND provider=?", (self.user_id, provider)):
            self.db.execute("UPDATE provider_credentials SET token_ciphertext=?, status='connected', updated_at=? WHERE user_id=? AND provider=?",
                            (ct, now, self.user_id, provider))
        else:
            self.db.insert("provider_credentials", {"id": new_id(), "user_id": self.user_id, "provider": provider, "scopes": "",
                                                    "token_ciphertext": ct, "expires_at": None, "status": "connected",
                                                    "created_at": now, "updated_at": now})
        self._cache.pop(provider, None)

    def revoke(self, provider: str) -> None:
        self.db.execute("DELETE FROM provider_credentials WHERE user_id=? AND provider=?", (self.user_id, provider))
        self._cache.pop(provider, None)
