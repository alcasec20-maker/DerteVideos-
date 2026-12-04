import os
import subprocess
from pathlib import Path

import pytest

os.environ.setdefault("DV_FFMPEG_PRESET", "ultrafast")


def ff(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def media(tmp_path_factory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("media")
    talk = d / "talk.mp4"
    # 6 s 1280x720 video; audio = tone 0-2 s, silence 2-3.5 s, tone 3.5-6 s
    ff("-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=6",
       "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=6",
       "-filter_complex", "[1:a]volume='if(between(t,2,3.5),0,1)':eval=frame[a]",
       "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-shortest", str(talk))
    broll = d / "broll.mp4"
    # 4 s video without audio with a hard scene change at 2 s
    ff("-f", "lavfi", "-i", "color=c=red:size=1920x1080:rate=30:duration=2",
       "-f", "lavfi", "-i", "testsrc=size=1920x1080:rate=30:duration=2",
       "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast",
       "-pix_fmt", "yuv420p", str(broll))
    img = d / "photo.png"
    ff("-f", "lavfi", "-i", "testsrc2=size=800x600", "-frames:v", "1", str(img))
    music = d / "music_bed.wav"
    ff("-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=10", str(music))
    voice = d / "voiceover.wav"
    ff("-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=5", str(voice))
    return {"talk": talk, "broll": broll, "image": img, "music": music, "voice": voice}


@pytest.fixture()
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("DV_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DV_SECRET_KEY", "test-secret-key-0123456789-abcdefghijklmnop")
    from dertevideos.services import build_context
    return build_context()
