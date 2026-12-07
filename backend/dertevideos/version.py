"""Deployed commit: written to BUILD_SHA by the deploy script before building the image."""
from functools import lru_cache
from pathlib import Path
import os


@lru_cache(maxsize=1)
def sha() -> str:
    p = Path(__file__).with_name("BUILD_SHA")
    try:
        v = p.read_text().strip() if p.is_file() else ""
    except OSError:          # unreadable marker must never break /healthz or startup
        v = ""
    return v or os.environ.get("DV_GIT_SHA", "") or "desconocido"
