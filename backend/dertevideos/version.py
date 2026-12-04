"""Deployed commit: written to BUILD_SHA by the deploy script before building the image."""
from functools import lru_cache
from pathlib import Path
import os


@lru_cache(maxsize=1)
def sha() -> str:
    p = Path(__file__).with_name("BUILD_SHA")
    return (p.read_text().strip() if p.is_file() else "") or os.environ.get("DV_GIT_SHA", "") or "desconocido"
