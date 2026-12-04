"""TEST-ONLY harness: runs API + worker with the provider doubles from
test_production.py so the production UI can be exercised in a browser
without external credentials. Never used by the application itself.
Usage: PYTHONPATH=. python tests/ui_harness.py <port>"""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault("DV_DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("DV_SECRET_KEY", "harness-secret-key-0123456789abcdefghijkl")
os.environ.setdefault("DV_FFMPEG_PRESET", "ultrafast")

import uvicorn  # noqa: E402
from PIL import Image  # noqa: E402

import test_production as tp  # noqa: E402
from dertevideos.agents import runtime  # noqa: E402
from dertevideos.api.app import create_app  # noqa: E402
from dertevideos.jobs.worker import process_one  # noqa: E402
from dertevideos.services import build_context  # noqa: E402

d = Path(tempfile.mkdtemp())
img = d / "forum.jpg"
Image.effect_mandelbrot((1920, 1080), (-2, -1.2, 1, 1.2), 60).convert("RGB").save(img)
vid = d / "river.mp4"
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24:duration=6",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(vid)], check=True)
files = {"image": [img], "video": [vid]}
llm = tp.FakeLLM()
runtime.PROVIDER_FACTORY = lambda creds: runtime.Providers(
    llm=llm, tts={"elevenlabs": tp.FakeTTS()}, aligner=None,
    sources=[tp.LocalSource("wikimedia", ("image",), files), tp.LocalSource("pexels", ("video", "image"), files)],
    generators={"image": tp.FakeImageGen()})

from dertevideos.providers import market as msrc  # noqa: E402
_yt = tp.FakeYouTube()
msrc.SOURCE_FACTORY = lambda db, creds: {"youtube": _yt, "wikimedia": tp.FakeWiki()}

from dertevideos.providers import market as msrc  # noqa: E402
_yt = tp.FakeYouTube()
msrc.SOURCE_FACTORY = lambda db, creds: {"youtube": _yt, "wikimedia": tp.FakeWiki()}

ctx = build_context()


def worker():
    wctx = build_context()
    while True:
        if not process_one(wctx, "harness"):
            time.sleep(0.5)


for _ in range(2):           # two parallel workers
    threading.Thread(target=worker, daemon=True).start()
uvicorn.run(create_app(ctx), host="127.0.0.1", port=int(sys.argv[1] if len(sys.argv) > 1 else 8078), log_level="warning")
