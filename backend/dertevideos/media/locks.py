"""Cross-process (and cross-container, shared /data volume) limit for heavy
FFmpeg/Blender work, so a small server (e.g. 2 vCPU) never renders several
heavy scenes at once. Uses fcntl.flock on N slot files."""
from __future__ import annotations

import fcntl
import os
import time
from contextlib import contextmanager
from pathlib import Path


def max_heavy() -> int:
    try:
        return max(1, int(os.environ.get("DV_MAX_HEAVY_RENDERS", "1")))
    except ValueError:
        return 1


def ffmpeg_threads() -> list[str]:
    """Extra encoder args limiting threads (DV_FFMPEG_THREADS, 0 = ffmpeg default)."""
    n = os.environ.get("DV_FFMPEG_THREADS", "0")
    return ["-threads", n] if n not in ("", "0") else []


@contextmanager
def heavy_slot(data_dir: Path, on_wait=None, poll: float = 2.0, timeout: float = 6 * 3600):
    d = Path(data_dir) / "locks"
    d.mkdir(parents=True, exist_ok=True)
    t0, f = time.time(), None
    waited = False
    while f is None:
        for i in range(max_heavy()):
            fh = open(d / f"heavy_{i}.lock", "a+")
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                f = fh
                break
            except BlockingIOError:
                fh.close()
        if f is None:
            if time.time() - t0 > timeout:
                raise TimeoutError("sin hueco de render pesado")
            if on_wait and not waited:
                on_wait()
                waited = True
            elif on_wait:
                on_wait()
            time.sleep(poll)
    try:
        yield
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()
