"""Minimal, (near-)free connectivity check per provider. Never prints secrets.
Usage: python -m dertevideos.providers.check   (reads .env / environment)"""
from __future__ import annotations

import os
import sys
import time

import re

import requests

T = 25


def redact(text: str) -> str:
    """Strip anything that looks like a credential from error text."""
    text = re.sub(r"([?&](?:key|api_key|token)=)[^&\s'\"]+", r"\1***", text)
    return re.sub(r"(sk-[A-Za-z0-9_-]{6})[A-Za-z0-9_-]+|(key_[a-f0-9]{6})[a-f0-9]+|(sk_[a-f0-9]{6})[a-f0-9]+",
                  lambda m: (m.group(1) or m.group(2) or m.group(3)) + "***", text)


def _env(*names: str) -> str:
    for n in names:
        if os.environ.get(n):
            return os.environ[n]
    return ""


STATUS_LABELS = {"ok": "Operativo", "not_configured": "Sin configurar", "invalid_key": "Clave inválida",
                 "insufficient_credit": "Saldo o cuota insuficiente", "rate_limited": "Límite de peticiones",
                 "connection_error": "Error de conexión", "error": "Error del proveedor"}
CREDIT_WORDS = ("credit balance", "insufficient_quota", "insufficient credit", "quota", "billing", "payment",
                "exceeded your current", "not enough credits", "quota_exceeded", "quotaexceeded", "balance")


def classify(code: int, text: str) -> str:
    t = (text or "").lower()
    if code in (401,):
        return "invalid_key"
    if code == 403 and ("quota" in t or "billing" in t):
        return "insufficient_credit"
    if code == 403:
        return "invalid_key"
    if code == 402 or any(w in t for w in CREDIT_WORDS) and code in (400, 429):
        return "insufficient_credit"
    if code == 429:
        return "rate_limited"
    return "error"


def _res(r, ok: bool, **extra) -> dict:
    if ok:
        return {"ok": True, "status": "ok", "http": r.status_code, **extra}
    st = classify(r.status_code, r.text)
    return {"ok": False, "status": st, "http": r.status_code, "error": redact(r.text[:240]), **extra}


def check_anthropic(k: str | None = None) -> dict:
    k = k or _env("ANTHROPIC_API_KEY")
    h = {"x-api-key": k, "anthropic-version": "2023-06-01"}
    r = requests.get("https://api.anthropic.com/v1/models", timeout=T, headers=h)
    if r.status_code != 200:
        return _res(r, False)
    models = [m["id"] for m in r.json().get("data", [])]
    # 1-token request: the only way to detect "credit balance too low" (cost ≈ 0,00001 USD).
    small = next((m for m in models if "haiku" in m), models[-1] if models else "claude-haiku-5-5")
    m = requests.post("https://api.anthropic.com/v1/messages", timeout=T, headers={**h, "content-type": "application/json"},
                      json={"model": small, "max_tokens": 1, "messages": [{"role": "user", "content": "ok"}]})
    return _res(m, m.status_code == 200, models=models[:20])


def check_openai(k: str | None = None) -> dict:
    k = k or _env("OPENAI_API_KEY")
    h = {"Authorization": f"Bearer {k}"}
    r = requests.get("https://api.openai.com/v1/models", timeout=T, headers=h)
    if r.status_code != 200:
        return _res(r, False)
    ids = sorted(m["id"] for m in r.json().get("data", []))
    keep = [i for i in ids if any(x in i for x in ("gpt-image", "embedding", "whisper", "transcribe", "tts", "gpt-4o", "gpt-4.1", "gpt-5"))]
    # tiny embedding (≈ 0,0000001 USD) detects "insufficient_quota" (no credit) that /models does not.
    e = requests.post("https://api.openai.com/v1/embeddings", timeout=T, headers=h,
                      json={"model": "text-embedding-3-small", "input": "ok"})
    return _res(e, e.status_code == 200, models=keep)


def check_pixabay(k: str | None = None) -> dict:
    k = k or _env("PIXABAY_API_KEY")
    r = requests.get("https://pixabay.com/api/videos/", timeout=T, params={"key": k, "q": "roman ruins", "per_page": 3})
    if r.status_code == 400 and "key" in r.text.lower():
        return {"ok": False, "status": "invalid_key", "http": 400, "error": "Pixabay rechaza la clave"}
    ok = r.status_code == 200
    hits = r.json().get("hits", []) if ok else []
    w = max((h.get("videos", {}).get("large", {}).get("width") or 0 for h in hits), default=0)
    return _res(r, ok, total=r.json().get("totalHits") if ok else None, max_width=w)


def check_elevenlabs(k: str | None = None) -> dict:
    k = k or _env("ELEVENLABS_API_KEY")
    r = requests.get("https://api.elevenlabs.io/v1/user/subscription", timeout=T, headers={"xi-api-key": k})
    if r.status_code != 200:
        return _res(r, False)
    d = r.json()
    left = d.get("character_limit", 0) - d.get("character_count", 0)
    v = requests.get("https://api.elevenlabs.io/v1/voices", timeout=T, headers={"xi-api-key": k})
    voices = v.json().get("voices", []) if v.status_code == 200 else []
    es = [x["name"] for x in voices if "es" in str((x.get("labels") or {})).lower() or "spanish" in str(x.get("labels")).lower()]
    if left <= 0:
        return {"ok": False, "status": "insufficient_credit", "http": 200, "error": "Sin caracteres disponibles en el plan", "chars_left": left}
    return {"ok": True, "status": "ok", "http": 200, "tier": d.get("tier"), "chars_left": left, "voices": len(voices), "spanish_voices": es[:10]}


def check_runway(k: str | None = None) -> dict:
    k = k or _env("RUNWAYML_API_SECRET", "RUNWAY_API_KEY")
    r = requests.get("https://api.dev.runwayml.com/v1/organization", timeout=T,
                     headers={"Authorization": f"Bearer {k}", "X-Runway-Version": os.environ.get("DV_RUNWAY_VERSION", "2024-11-06")})
    if r.status_code != 200:
        return _res(r, False)
    d = r.json()
    if (d.get("creditBalance") or 0) <= 0:
        return {"ok": False, "status": "insufficient_credit", "http": 200, "error": "Saldo de créditos Runway: 0", "credits": d.get("creditBalance")}
    return {"ok": True, "status": "ok", "http": 200, "credits": d.get("creditBalance")}


def check_youtube(k: str | None = None) -> dict:
    k = k or _env("YOUTUBE_API_KEY")
    # i18nRegions costs 1 quota unit (of 10,000/day): effectively free.
    r = requests.get("https://www.googleapis.com/youtube/v3/i18nRegions", timeout=T, params={"part": "snippet", "hl": "es", "key": k})
    if r.status_code == 400 and "api key not valid" in r.text.lower():
        return {"ok": False, "status": "invalid_key", "http": 400, "error": "Google indica que la clave no es válida"}
    return _res(r, r.status_code == 200)


def check_pexels(k: str | None = None) -> dict:
    k = k or _env("PEXELS_API_KEY")
    r = requests.get("https://api.pexels.com/v1/search", timeout=T, params={"query": "ruins", "per_page": 1}, headers={"Authorization": k})
    return _res(r, r.status_code == 200)


def check_blender(_k=None) -> dict:
    from ..media.blender import engine
    return engine.selftest()


CHECKS = {"anthropic": check_anthropic, "openai": check_openai, "pixabay": check_pixabay, "elevenlabs": check_elevenlabs,
          "runway": check_runway, "youtube": check_youtube, "pexels": check_pexels, "blender": check_blender}
KEYLESS_CHECKS = {"blender"}


def check_one(name: str, key: str | None) -> dict:
    t0 = time.time()
    if name not in KEYLESS_CHECKS and not key:
        return {"ok": False, "status": "not_configured", "error": "Sin clave configurada", "ms": 0}
    try:
        out = CHECKS[name](key)
    except requests.exceptions.RequestException as e:
        out = {"ok": False, "status": "connection_error", "error": redact(f"{type(e).__name__}: {str(e)[:200]}")}
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "status": "error", "error": redact(f"{type(e).__name__}: {str(e)[:300]}")[:300]}
    out["ms"] = int((time.time() - t0) * 1000)
    out["label"] = STATUS_LABELS.get(out.get("status"), out.get("status"))
    return out


def run_all(keys: dict | None = None) -> dict:
    keys = keys if keys is not None else {n: _env(*{"anthropic": ("ANTHROPIC_API_KEY",), "openai": ("OPENAI_API_KEY",),
                                                    "pixabay": ("PIXABAY_API_KEY",), "elevenlabs": ("ELEVENLABS_API_KEY",),
                                                    "runway": ("RUNWAYML_API_SECRET", "RUNWAY_API_KEY"), "youtube": ("YOUTUBE_API_KEY",),
                                                    "pexels": ("PEXELS_API_KEY",)}.get(n, ("",))) for n in CHECKS}
    return {name: check_one(name, keys.get(name)) for name in CHECKS if name in keys or name in KEYLESS_CHECKS}


if __name__ == "__main__":
    try:
        from dotenv import load_dotenv
        load_dotenv(os.environ.get("DV_ENV_FILE", "../.env"))
    except ImportError:
        pass
    import json
    res = run_all()
    print(json.dumps(res, ensure_ascii=False, indent=1))
    sys.exit(0 if all(v.get("ok") for v in res.values()) else 1)
