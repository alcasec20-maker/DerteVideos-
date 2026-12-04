"""Headless Blender execution: binary discovery, isolated subprocess runs of the controlled template,
live progress parsing, FFmpeg encoding and a real self-test render.

Isolation of the Blender process:
  * no AI-generated code: only bpy_runner.py (fixed template) with a validated JSON job;
  * clean environment (PATH/HOME/TMP only) — API keys, DV_* secrets and database paths are never passed;
  * private temporary working directory; models/textures are copied in, outputs copied out;
  * --factory-startup (no user add-ons/startup files), --disable-autoexec (no scripts embedded in .blend);
  * CPU-thread cap, wall-clock timeout, max output file size, lower scheduling priority.
Concurrency is limited by the caller with media.locks.heavy_slot (DV_MAX_HEAVY_RENDERS).
"""
from __future__ import annotations

import json
import os
import resource
import shutil
import subprocess
import tempfile
import time
from functools import lru_cache
from pathlib import Path

RUNNER = Path(__file__).with_name("bpy_runner.py")
COMMON_PATHS = ["/usr/bin/blender", "/usr/local/bin/blender", "/opt/blender/blender", "/snap/bin/blender",
                "/Applications/Blender.app/Contents/MacOS/Blender"]


class BlenderError(RuntimeError):
    pass


def find_binary() -> str | None:
    env = (os.environ.get("DV_BLENDER_BIN") or "").strip()
    if env and (Path(env).is_file() or shutil.which(env)):
        return shutil.which(env) or env
    w = shutil.which("blender")
    if w:
        return w
    return next((p for p in COMMON_PATHS if Path(p).is_file()), None)


@lru_cache(maxsize=1)
def _version(path: str) -> str | None:
    try:
        p = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=60, env=_clean_env(tempfile.gettempdir()))
        line = next((ln for ln in p.stdout.splitlines() if ln.startswith("Blender")), "")
        return line.strip() or None
    except Exception:  # noqa: BLE001
        return None


def binary_info() -> dict:
    b = find_binary()
    return {"path": b, "version": _version(b) if b else None, "device": device(), "threads": threads()}


def available() -> bool:
    return find_binary() is not None


def threads() -> int:
    return max(1, int(os.environ.get("DV_BLENDER_THREADS", os.environ.get("DV_FFMPEG_THREADS") or 2)))


def device() -> str:
    return "GPU" if os.environ.get("DV_BLENDER_DEVICE", "CPU").upper() == "GPU" else "CPU"


def max_height() -> int:
    return int(os.environ.get("DV_BLENDER_MAX_HEIGHT", "2160" if device() == "GPU" else "720"))


def samples() -> int:
    return int(os.environ.get("DV_BLENDER_SAMPLES", "64" if device() == "GPU" else "16"))


def max_minutes() -> float:
    return float(os.environ.get("DV_BLENDER_MAX_MINUTES", "25"))


def _clean_env(home: str) -> dict:
    env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": home, "TMPDIR": home,
           "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "OMP_NUM_THREADS": str(threads())}
    for k in ("CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES", "NVIDIA_DRIVER_CAPABILITIES"):   # GPU worker only
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


def _limits():
    os.setsid()
    try:
        os.nice(10)
    except OSError:
        pass
    gb = 1024 ** 3
    resource.setrlimit(resource.RLIMIT_FSIZE, (8 * gb, 8 * gb))      # no runaway outputs
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run_job(job: dict, *, on_line=None, timeout: float | None = None) -> tuple[dict, Path]:
    """Run the template in an isolated temp dir. Returns (DVDONE info, workdir). Caller removes workdir.
    on_line(line, workdir) receives DVFRAME/DVSTAGE/DVWARN lines as they happen."""
    b = find_binary()
    if not b:
        raise BlenderError("Blender no está instalado en este worker (DV_BLENDER_BIN)")
    work = Path(tempfile.mkdtemp(prefix="dvblender_"))
    os.chmod(work, 0o700)
    job = json.loads(json.dumps(job))
    # copy referenced files into the sandbox dir so Blender never sees the storage tree
    for i, o in enumerate(job.get("objects", [])):
        if o.get("model_path"):
            src = Path(o["model_path"])
            dst = work / "in" / f"m{i}{src.suffix.lower()}"
            dst.parent.mkdir(exist_ok=True)
            shutil.copyfile(src, dst)
            if src.suffix.lower() == ".gltf":                  # sidecar .bin/textures next to a .gltf
                for side in src.parent.glob("*"):
                    if side.suffix.lower() in (".bin", ".png", ".jpg", ".jpeg", ".ktx2", ".webp"):
                        shutil.copyfile(side, dst.parent / side.name)
            o["model_path"] = str(dst)
        tp = (o.get("material") or {}).get("texture_path")
        if tp:
            dst = work / "in" / f"t{i}{Path(tp).suffix.lower()}"
            dst.parent.mkdir(exist_ok=True)
            shutil.copyfile(tp, dst)
            o["material"]["texture_path"] = str(dst)
    out = work / "out"
    out.mkdir()
    job["outdir"] = str(out)
    jf = work / "job.json"
    jf.write_text(json.dumps(job), encoding="utf-8")
    cmd = [b, "-b", "--factory-startup", "-noaudio", "--disable-autoexec", "-t", str(threads()),
           "--python-exit-code", "3", "-P", str(RUNNER), "--", str(jf)]
    p = subprocess.Popen(cmd, cwd=work, env=_clean_env(str(work)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, bufsize=1, preexec_fn=_limits)
    done, tail = None, []
    deadline = time.time() + (timeout or max_minutes() * 60)
    try:
        for line in p.stdout:
            line = line.rstrip()
            tail = (tail + [line])[-60:]
            if line.startswith("DVDONE "):
                done = json.loads(line[7:])
            if on_line and line.startswith(("DVFRAME", "DVSTAGE", "DVWARN")):
                on_line(line, work)
            if time.time() > deadline:
                raise BlenderError(f"Blender superó el tiempo máximo ({int((timeout or max_minutes() * 60) / 60)} min)")
        p.wait(timeout=30)
    except BaseException:
        try:
            os.killpg(p.pid, 9)
        except ProcessLookupError:
            pass
        shutil.rmtree(work, ignore_errors=True)
        raise
    if p.returncode != 0 or not done:
        shutil.rmtree(work, ignore_errors=True)
        err = "\n".join(x for x in tail if "Error" in x or "Traceback" in x or "DVWARN" in x)[-800:] or "\n".join(tail[-8:])
        raise BlenderError(f"Blender terminó con código {p.returncode}: {err}")
    return done, work


def encode(frames_dir: Path, out: Path, *, fps: int, width: int, height: int, ffmpeg_bin: str = "ffmpeg", crf: int = 18) -> Path:
    frames = sorted(frames_dir.glob("f_*.png"))
    if not frames:
        raise BlenderError("Blender no produjo fotogramas")
    pattern = str(frames_dir / f"f_%0{len(frames[0].stem) - 2}d.png")
    from ..locks import ffmpeg_threads
    cmd = [ffmpeg_bin, "-loglevel", "error", "-y", "-framerate", str(fps), "-start_number", frames[0].stem[2:].lstrip("0") or "0",
           "-i", pattern, "-vf", f"scale={width}:{height}:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-preset",
           os.environ.get("DV_FFMPEG_PRESET", "veryfast"), "-crf", str(crf), *ffmpeg_threads(), "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True, timeout=1800)
    return out


def selftest() -> dict:
    """Real render: a lit cube, 1 frame at 64×36, 4 samples. Proves binary + template + Cycles work here."""
    b = find_binary()
    if not b:
        return {"ok": False, "status": "not_configured", "error": "Blender no está instalado en este contenedor"}
    from .spec import normalise
    job = normalise({"objects": [{"id": "cube", "kind": "primitive", "shape": "cube", "location": [0, 0, 0.5],
                                  "material": {"color": "#ff5935"}},
                                 {"id": "floor", "kind": "terrain", "location": [0, 0, 0], "size": [10, 10]}]},
                    duration_s=0.5, fps=2, resolution=(64, 36), resolve_model=lambda _: None, resolve_texture=lambda _: None)
    job.update({"mode": "sketch", "render": {"samples": 4, "device": "CPU", "threads": 1, "bounces": 2}})
    t = time.time()
    try:
        info, work = run_job(job, timeout=180)
    except BlenderError as e:
        return {"ok": False, "status": "error", "error": str(e)[:400], "binary": b}
    try:
        png = work / "out" / "sketch.png"
        ok = png.is_file() and png.stat().st_size > 100
        return {"ok": ok, "status": "ok" if ok else "error", "binary": b, "version": info.get("blender"),
                "render_seconds": round(time.time() - t, 2), "device": device(), **({} if ok else {"error": "sin imagen de salida"})}
    finally:
        shutil.rmtree(work, ignore_errors=True)
