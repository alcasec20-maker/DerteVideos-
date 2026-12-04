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


def check_anthropic(k: str | None = None) -> dict:
    k = k or _env("ANTHROPIC_API_KEY")
    r = requests.get("https://api.anthropic.com/v1/models", timeout=T,
                     headers={"x-api-key": k, "anthropic-version": "2023-06-01"})
    ok = r.status_code == 200
    models = [m["id"] for m in r.json().get("data", [])] if ok else []
    return {"ok": ok, "status": r.status_code, "models": models[:20], "error": None if ok else r.text[:200]}


def check_openai(k: str | None = None) -> dict:
    k = k or _env("OPENAI_API_KEY")
    r = requests.get("https://api.openai.com/v1/models", timeout=T, headers={"Authorization": f"Bearer {k}"})
    ok = r.status_code == 200
    ids = sorted(m["id"] for m in r.json().get("data", [])) if ok else []
    keep = [i for i in ids if any(x in i for x in ("gpt-image", "dall-e", "embedding", "whisper", "transcribe", "tts", "gpt-4o", "gpt-4.1", "gpt-5", "o4"))]
    return {"ok": ok, "status": r.status_code, "models": keep, "error": None if ok else r.text[:200]}


def check_pixabay(k: str | None = None) -> dict:
    k = k or _env("PIXABAY_API_KEY")
    r = requests.get("https://pixabay.com/api/videos/", timeout=T, params={"key": k, "q": "roman ruins", "per_page": 3})
    ok = r.status_code == 200
    hits = r.json().get("hits", []) if ok else []
    w = max((h.get("videos", {}).get("large", {}).get("width") or 0 for h in hits), default=0)
    return {"ok": ok, "status": r.status_code, "total": r.json().get("totalHits") if ok else None, "max_width": w,
            "error": None if ok else r.text[:200]}


def check_elevenlabs(k: str | None = None) -> dict:
    k = k or _env("ELEVENLABS_API_KEY")
    r = requests.get("https://api.elevenlabs.io/v1/user/subscription", timeout=T, headers={"xi-api-key": k})
    ok = r.status_code == 200
    d = r.json() if ok else {}
    v = requests.get("https://api.elevenlabs.io/v1/voices", timeout=T, headers={"xi-api-key": k})
    voices = v.json().get("voices", []) if v.status_code == 200 else []
    es = [x["name"] for x in voices if "es" in str((x.get("labels") or {})).lower() or "spanish" in str(x.get("labels")).lower()]
    return {"ok": ok and v.status_code == 200, "status": [r.status_code, v.status_code], "tier": d.get("tier"),
            "chars_left": (d.get("character_limit", 0) - d.get("character_count", 0)) if ok else None,
            "voices": len(voices), "spanish_voices": es[:10], "error": None if ok else r.text[:200]}


def check_runway(k: str | None = None) -> dict:
    k = k or _env("RUNWAYML_API_SECRET", "RUNWAY_API_KEY")
    r = requests.get("https://api.dev.runwayml.com/v1/organization", timeout=T,
                     headers={"Authorization": f"Bearer {k}", "X-Runway-Version": os.environ.get("DV_RUNWAY_VERSION", "2024-11-06")})
    ok = r.status_code == 200
    d = r.json() if ok else {}
    return {"ok": ok, "status": r.status_code, "credits": d.get("creditBalance"), "tier": (d.get("tier") or {}).get("models") if ok else None,
            "error": None if ok else r.text[:200]}


def check_youtube(k: str | None = None) -> dict:
    k = k or _env("YOUTUBE_API_KEY")
    # i18nRegions costs 1 quota unit (of 10,000/day): effectively free.
    r = requests.get("https://www.googleapis.com/youtube/v3/i18nRegions", timeout=T, params={"part": "snippet", "hl": "es", "key": k})
    ok = r.status_code == 200
    return {"ok": ok, "status": r.status_code, "error": None if ok else redact(r.text[:200])}


CHECKS = {"youtube": check_youtube, "anthropic": check_anthropic, "openai": check_openai, "pixabay": check_pixabay,
          "elevenlabs": check_elevenlabs, "runway": check_runway}


def run_all(keys: dict | None = None) -> dict:
    out = {}
    for name, fn in CHECKS.items():
        t0 = time.time()
        k = (keys or {}).get(name)
        if keys is not None and not k:
            out[name] = {"ok": False, "error": "sin clave configurada", "ms": 0}
            continue
        try:
            out[name] = fn(k)
        except Exception as e:  # noqa: BLE001
            out[name] = {"ok": False, "error": redact(f"{type(e).__name__}: {str(e)[:300]}")[:220]}
        out[name]["ms"] = int((time.time() - t0) * 1000)
    return out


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
