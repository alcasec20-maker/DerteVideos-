"""Image / video generation providers and the Blender adapter.

Status: OpenAI Images and Runway implemented against their public APIs; not
verified live from the build environment (no outbound network). Blender is
only used when a `blender` binary is present (DV_BLENDER_BIN).
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import time
from pathlib import Path

import requests


class GenerationError(Exception):
    pass


class OpenAIImages:
    name, price_key = "openai_image", "image_gen_each"
    URL = "https://api.openai.com/v1/images/generations"

    def __init__(self, api_key: str, model: str | None = None):
        self.key = api_key
        self.model = model or os.environ.get("DV_IMAGE_MODEL", "gpt-image-1")

    def generate(self, prompt: str, out: Path, *, size: str = "1536x1024", quality: str = "high") -> Path:
        r = requests.post(self.URL, headers={"Authorization": f"Bearer {self.key}"}, timeout=300,
                          json={"model": self.model, "prompt": prompt, "size": size, "quality": quality, "n": 1})
        if r.status_code != 200:
            raise GenerationError(f"OpenAI Images {r.status_code}: {r.text[:300]}")
        d = r.json()["data"][0]
        if d.get("b64_json"):
            out.write_bytes(base64.b64decode(d["b64_json"]))
        elif d.get("url"):
            out.write_bytes(requests.get(d["url"], timeout=120).content)
        else:
            raise GenerationError("respuesta sin imagen")
        return out


def _edits_with_refs(self, prompt: str, refs: list[Path], out: Path, *, size: str = "1536x1024", quality: str = "high") -> Path:
    """gpt-image-1 image edits with reference images (character/set consistency)."""
    files = [("image[]", (p.name, open(p, "rb"), "image/png")) for p in refs[:4]]
    try:
        r = requests.post("https://api.openai.com/v1/images/edits", headers={"Authorization": f"Bearer {self.key}"}, timeout=300,
                          files=files, data={"model": self.model, "prompt": prompt, "size": size, "quality": quality})
    finally:
        for _, f in files:
            f[1].close()
    if r.status_code != 200:
        raise GenerationError(f"OpenAI Images edits {r.status_code}: {r.text[:300]}")
    d = r.json()["data"][0]
    out.write_bytes(base64.b64decode(d["b64_json"]) if d.get("b64_json") else requests.get(d["url"], timeout=120).content)
    return out


OpenAIImages.generate_with_refs = _edits_with_refs


class RunwayVideo:
    """Runway image-to-video (task API with polling)."""
    name, price_key = "runway", "video_gen_per_second"
    BASE = "https://api.dev.runwayml.com/v1"

    RATIOS = {"gen4_turbo": "1280:720", "gen3a_turbo": "1280:768"}

    def __init__(self, api_key: str, model: str | None = None):
        self.key = api_key
        self.models = [m.strip() for m in (model or os.environ.get("DV_RUNWAY_MODELS", "gen4_turbo,gen3a_turbo")).split(",") if m.strip()]
        self.model = self.models[0]

    def _h(self):
        return {"Authorization": f"Bearer {self.key}", "X-Runway-Version": os.environ.get("DV_RUNWAY_VERSION", "2024-11-06")}

    def generate(self, prompt: str, image: Path, out: Path, *, seconds: int = 5, ratio: str = "1280:720",
                 timeout: float = 900) -> Path:
        uri = "data:image/png;base64," + base64.b64encode(image.read_bytes()).decode()
        last = ""
        tid = None
        for model in self.models:          # automatic model selection: first one the account can use
            r = requests.post(f"{self.BASE}/image_to_video", headers=self._h(), timeout=60, json={
                "model": model, "promptImage": uri, "promptText": prompt[:1000], "ratio": self.RATIOS.get(model, ratio),
                "duration": seconds})
            if r.status_code in (200, 201):
                tid, self.model = r.json()["id"], model
                break
            last = f"{model}: {r.status_code} {r.text[:200]}"
            if r.status_code not in (400, 403, 404):
                break
        if not tid:
            raise GenerationError(f"Runway: {last}")
        t0 = time.time()
        while time.time() - t0 < timeout:
            time.sleep(6)
            s = requests.get(f"{self.BASE}/tasks/{tid}", headers=self._h(), timeout=30).json()
            if s.get("status") == "SUCCEEDED":
                out.write_bytes(requests.get(s["output"][0], timeout=300).content)
                return out
            if s.get("status") in ("FAILED", "CANCELLED"):
                raise GenerationError(f"Runway: {s.get('failure') or s.get('status')}")
        raise GenerationError("Runway: tiempo de espera agotado")


BLENDER_PARALLAX = r'''
import bpy, sys, math
argv = sys.argv[sys.argv.index("--") + 1:]
layers, out, frames, w, h = argv[0].split(","), argv[1], int(argv[2]), int(argv[3]), int(argv[4])
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE"
sc.render.resolution_x, sc.render.resolution_y, sc.frame_end = w, h, frames
sc.render.image_settings.file_format = "FFMPEG"; sc.render.ffmpeg.format = "MPEG4"; sc.render.ffmpeg.codec = "H264"
sc.render.filepath = out
bpy.ops.preferences.addon_enable(module="io_import_images_as_planes") if hasattr(bpy.ops.import_image, "to_plane") is False else None
for i, path in enumerate(layers):            # back to front: each layer further from camera
    if hasattr(bpy.ops.import_image, "to_plane"):
        bpy.ops.import_image.to_plane(files=[{"name": path}], shader="EMISSION")
    else:
        bpy.ops.import_image.to_plane(filepath=path)
    ob = bpy.context.selected_objects[0]
    depth = (len(layers) - i) * 2.0
    ob.location = (0, depth, 0); ob.rotation_euler = (math.radians(90), 0, 0); ob.scale = (depth * 0.9,) * 3
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); sc.collection.objects.link(cam); sc.camera = cam
cam.rotation_euler = (math.radians(90), 0, 0)
cam.location = (-0.6, -6, 0); cam.keyframe_insert("location", frame=1)
cam.location = (0.6, -5.2, 0.15); cam.keyframe_insert("location", frame=frames)
bpy.ops.render.render(animation=True)
'''


class Blender:
    """Headless Blender runner. Implemented template: multi-layer 2.5D parallax
    camera move (requires pre-separated image layers). Complex cinematic 3D
    scenes need external models/assets and are NOT generated from primitives."""
    name = "blender"

    def __init__(self, binary: str | None = None):
        self.bin = binary or os.environ.get("DV_BLENDER_BIN") or shutil.which("blender")

    @property
    def available(self) -> bool:
        return bool(self.bin)

    def parallax(self, layers: list[Path], out: Path, seconds: float, fps: int, w: int, h: int, workdir: Path) -> Path:
        if not self.available:
            raise GenerationError("Blender no está instalado en este worker")
        script = workdir / "parallax.py"
        script.write_text(BLENDER_PARALLAX)
        frames = max(2, int(seconds * fps))
        p = subprocess.run([self.bin, "-b", "-noaudio", "-P", str(script), "--", ",".join(map(str, layers)), str(out),
                            str(frames), str(w), str(h)], capture_output=True, text=True, timeout=3600)
        if p.returncode != 0 or not out.exists():
            raise GenerationError("Blender falló: " + p.stderr[-800:])
        return out


def available_generators(creds) -> dict:
    g = {}
    if creds.get("openai"):
        g["image"] = OpenAIImages(creds.get("openai"))
    if creds.get("runway"):
        g["video"] = RunwayVideo(creds.get("runway"))
    b = Blender()
    if b.available:
        g["blender"] = b
    return g
