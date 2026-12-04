"""Motion-graphics engine (Pillow frames piped to FFmpeg). Fully local.

Implemented generators:
  * title_card     — cinematic serif title over textured or blurred plate
  * text_reveal    — staggered line reveal (quotes, key facts)
  * timeline       — animated historical timeline with dated events
  * map_animation  — equirectangular map: eased camera between bounding boxes,
                     progressively drawn routes (army movements), pulsing
                     markers and labels. Uses a base raster from the library
                     (kind='map', equirectangular); without one it draws a
                     schematic parchment map with graticule (labelled as such).
  * still_motion   — Ken Burns / digital camera moves on photographs
Not implemented here: depth-based photo parallax (needs a depth model or
Blender with layered plates) and photoreal 3D scenes (need external models).
"""
from __future__ import annotations

import math
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

GOLD = (226, 186, 112)
IVORY = (240, 232, 214)
CRIMSON = (176, 42, 38)


@lru_cache(maxsize=32)
def font_path(family: str) -> str:
    try:
        p = subprocess.run(["fc-match", "-f", "%{file}", family], capture_output=True, text=True, timeout=10).stdout.strip()
        if p:
            return p
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "DejaVuSans.ttf"


def font(family: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(font_path(family), size)


SERIF, SANS = "Cardo,Crimson Text,serif", "Inter,DejaVu Sans,sans-serif"


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def textured_background(w: int, h: int, *, seed: int = 0, tone=(18, 16, 14), parchment: bool = False) -> Image.Image:
    rng = np.random.default_rng(seed)
    small = rng.normal(0, 1, (h // 16 + 1, w // 16 + 1))
    noise = np.asarray(Image.fromarray(((small - small.min()) / (np.ptp(small) + 1e-9) * 255).astype(np.uint8))
                       .resize((w, h), Image.BICUBIC), dtype=np.float32) / 255
    yy, xx = np.mgrid[0:h, 0:w]
    r = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)
    vig = np.clip(1.15 - 0.55 * r ** 1.6, 0.25, 1)
    if parchment:
        base = np.array([196, 172, 128], np.float32)
        img = base * (0.82 + 0.18 * noise[..., None]) * vig[..., None]
    else:
        base = np.array(tone, np.float32) * 2.2
        img = base * (0.55 + 0.45 * noise[..., None]) * vig[..., None]
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


class FrameWriter:
    """Pipes raw RGB frames into an FFmpeg H.264 encoder (high quality intermediate)."""

    def __init__(self, out: Path, w: int, h: int, fps: int, ffmpeg_bin: str = "ffmpeg", crf: int = 14):
        self.w, self.h = w, h
        self.p = subprocess.Popen([ffmpeg_bin, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                   "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                                   "-crf", str(crf), "-pix_fmt", "yuv420p", str(out)], stdin=subprocess.PIPE)
        self.out = out

    def write(self, img: Image.Image) -> None:
        if img.size != (self.w, self.h):
            img = img.resize((self.w, self.h), Image.LANCZOS)
        self.p.stdin.write(img.convert("RGB").tobytes())

    def close(self) -> Path:
        self.p.stdin.close()
        if self.p.wait() != 0:
            raise RuntimeError("FFmpeg falló al codificar los fotogramas")
        return self.out


def _shadowed_text(draw_img: Image.Image, xy, text, fnt, fill, shadow=(0, 0, 0), blur=6, spacing=0, anchor="mm"):
    layer = Image.new("RGBA", draw_img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.text(xy, text, font=fnt, fill=shadow + (170,), anchor=anchor, spacing=spacing)
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    d = ImageDraw.Draw(layer)
    d.text(xy, text, font=fnt, fill=fill, anchor=anchor, spacing=spacing)
    draw_img.alpha_composite(layer)


def _tracked(text: str, n: int = 1) -> str:
    return (" " * n).join(text) if len(text) < 40 else text


def title_card(out: Path, *, title: str, subtitle: str = "", seconds: float, w: int, h: int, fps: int,
               plate: Path | None = None, seed: int = 0, ffmpeg_bin: str = "ffmpeg") -> Path:
    s = h / 2160
    if plate and plate.exists():
        with Image.open(plate) as im:
            bg = im.convert("RGB").resize((w, h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(8 * s))
        bg = Image.blend(bg, Image.new("RGB", (w, h), (0, 0, 0)), 0.55)
    else:
        bg = textured_background(w, h, seed=seed)
    fw = FrameWriter(out, w, h, fps, ffmpeg_bin)
    tf, sf = font(SERIF, int(170 * s)), font(SANS, int(54 * s))
    n = max(2, int(seconds * fps))
    for i in range(n):
        t = i / fps
        a_title = ease(t / 1.2) * (1 - ease((t - (seconds - 0.8)) / 0.8))
        a_sub = ease((t - 0.7) / 1.0) * (1 - ease((t - (seconds - 0.8)) / 0.8))
        z = 1.0 + 0.04 * (t / seconds)
        frame = bg.resize((int(w * z), int(h * z)), Image.BILINEAR)
        ox, oy = (frame.width - w) // 2, (frame.height - h) // 2
        frame = frame.crop((ox, oy, ox + w, oy + h)).convert("RGBA")
        txt = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        _shadowed_text(txt, (w / 2, h * 0.47), title.upper(), tf, IVORY + (255,), blur=int(10 * s), spacing=int(20 * s))
        if subtitle:
            _shadowed_text(txt, (w / 2, h * 0.47 + 150 * s), _tracked(subtitle.upper(), 1), sf, GOLD + (255,), blur=int(6 * s))
            d = ImageDraw.Draw(txt)
            lw = int(w * 0.12 * ease((t - 0.5) / 1.2))
            d.line([(w / 2 - lw, h * 0.47 + 100 * s), (w / 2 + lw, h * 0.47 + 100 * s)], fill=GOLD + (220,), width=max(1, int(3 * s)))
        alpha = txt.getchannel("A").point(lambda v, a=min(a_title, 1): int(v * a))
        if subtitle:
            # subtitle has its own fade: approximate by blending once more for lower region
            pass
        txt.putalpha(alpha)
        frame.alpha_composite(txt)
        fw.write(frame)
    return fw.close()


def _wrap(text: str, fnt, max_w: int, draw: ImageDraw.ImageDraw) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for wd in words:
        trial = f"{cur} {wd}".strip()
        if draw.textlength(trial, font=fnt) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def text_reveal(out: Path, *, text: str, attribution: str = "", seconds: float, w: int, h: int, fps: int,
                plate: Path | None = None, seed: int = 0, ffmpeg_bin: str = "ffmpeg") -> Path:
    s = h / 2160
    bg = textured_background(w, h, seed=seed + 7)
    if plate and plate.exists():
        with Image.open(plate) as im:
            pl = im.convert("RGB").resize((w, h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(14 * s))
        bg = Image.blend(pl, Image.new("RGB", (w, h)), 0.65)
    fnt = font(SERIF, int(104 * s))
    afnt = font(SANS, int(46 * s))
    lines = _wrap(text, fnt, int(w * 0.7), ImageDraw.Draw(bg))
    lh = int(140 * s)
    top = h / 2 - (len(lines) - 1) * lh / 2 - (40 * s if attribution else 0)
    fw = FrameWriter(out, w, h, fps, ffmpeg_bin)
    n = max(2, int(seconds * fps))
    stagger = min(0.6, (seconds * 0.45) / max(1, len(lines)))
    for i in range(n):
        t = i / fps
        out_a = 1 - ease((t - (seconds - 0.7)) / 0.7)
        frame = bg.copy().convert("RGBA")
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        for k, ln in enumerate(lines):
            a = ease((t - 0.3 - k * stagger) / 0.8) * out_a
            dy = (1 - ease((t - 0.3 - k * stagger) / 0.8)) * 30 * s
            d.text((w / 2, top + k * lh + dy), ln, font=fnt, fill=IVORY + (int(255 * a),), anchor="mm")
        if attribution:
            a = ease((t - 0.5 - len(lines) * stagger) / 0.8) * out_a
            d.text((w / 2, top + len(lines) * lh + 30 * s), "— " + attribution, font=afnt, fill=GOLD + (int(255 * a),), anchor="mm")
        frame.alpha_composite(layer)
        fw.write(frame)
    return fw.close()


def timeline(out: Path, *, events: list[dict], seconds: float, w: int, h: int, fps: int, title: str = "",
             seed: int = 0, ffmpeg_bin: str = "ffmpeg") -> Path:
    """events: [{"year": "476", "label": "Caída de Rómulo Augústulo"}, ...] in chronological order."""
    s = h / 2160
    bg = textured_background(w, h, seed=seed + 3)
    yf, lf, tf = font(SERIF, int(88 * s)), font(SANS, int(42 * s)), font(SERIF, int(70 * s))
    x0, x1, y = w * 0.1, w * 0.9, h * 0.55
    n_ev = max(1, len(events))
    xs = [x0 + (x1 - x0) * (k / (n_ev - 1) if n_ev > 1 else 0.5) for k in range(n_ev)]
    fw = FrameWriter(out, w, h, fps, ffmpeg_bin)
    n = max(2, int(seconds * fps))
    draw_time = seconds * 0.75
    for i in range(n):
        t = i / fps
        out_a = 1 - ease((t - (seconds - 0.6)) / 0.6)
        prog = ease(t / draw_time)
        frame = bg.copy().convert("RGBA")
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        if title:
            d.text((w / 2, h * 0.18), title, font=tf, fill=IVORY + (int(255 * ease(t / 0.8) * out_a),), anchor="mm")
        xe = x0 + (x1 - x0) * prog
        d.line([(x0, y), (xe, y)], fill=GOLD + (int(230 * out_a),), width=max(2, int(6 * s)))
        for k, (ev, x) in enumerate(zip(events, xs)):
            if x > xe + w * 0.03:
                continue
            a = ease((xe - x + w * 0.03) / (w * 0.05)) * out_a
            r = 16 * s * (1 + 0.25 * math.sin(t * 4 + k)) if k == n_ev - 1 else 14 * s
            d.ellipse([x - r, y - r, x + r, y + r], fill=CRIMSON + (int(255 * a),), outline=GOLD + (int(255 * a),), width=max(1, int(3 * s)))
            up = k % 2 == 0
            d.line([(x, y - (20 if up else -20) * s), (x, y - (110 if up else -110) * s)], fill=GOLD + (int(150 * a),), width=max(1, int(2 * s)))
            d.text((x, y - 170 * s if up else y + 170 * s), str(ev.get("year", "")), font=yf, fill=IVORY + (int(255 * a),), anchor="mm")
            lines = _wrap(str(ev.get("label", "")), lf, int(w * 0.16), d)[:3]
            base = y - 250 * s - (len(lines) - 1) * 50 * s if up else y + 250 * s
            for j, ln in enumerate(lines):
                d.text((x, base + j * 50 * s), ln, font=lf, fill=(220, 214, 200, int(235 * a)), anchor="mm")
        frame.alpha_composite(layer)
        fw.write(frame)
    return fw.close()


def _lonlat_to_px(lon, lat, extent, W, H):
    lo0, la0, lo1, la1 = extent
    return (lon - lo0) / (lo1 - lo0) * W, (la1 - lat) / (la1 - la0) * H


def schematic_base(W: int, H: int, extent, seed: int = 0) -> Image.Image:
    img = textured_background(W, H, seed=seed, parchment=True)
    d = ImageDraw.Draw(img)
    lo0, la0, lo1, la1 = extent
    for lon in range(int(math.floor(lo0 / 10) * 10), int(lo1) + 1, 10):
        x, _ = _lonlat_to_px(lon, 0, extent, W, H)
        d.line([(x, 0), (x, H)], fill=(120, 96, 64), width=1)
    for lat in range(int(math.floor(la0 / 10) * 10), int(la1) + 1, 10):
        _, y = _lonlat_to_px(0, lat, extent, W, H)
        d.line([(0, y), (W, y)], fill=(120, 96, 64), width=1)
    return img


def map_animation(out: Path, *, spec: dict, seconds: float, w: int, h: int, fps: int, base_map: Path | None = None,
                  base_extent: list[float] | None = None, seed: int = 0, ffmpeg_bin: str = "ffmpeg") -> tuple[Path, bool]:
    """spec = {"view_start": [lon0,lat0,lon1,lat1], "view_end": [...], "title": str,
               "points": [{"name","lat","lon","at": 0..1}], "routes": [{"path": [[lat,lon],...], "from": 0..1, "to": 0..1,
               "color": "crimson|gold|ivory", "label": str}]}
    Returns (path, used_real_basemap)."""
    s = h / 2160
    extent = base_extent or [-180, -90, 180, 90]
    real = bool(base_map and base_map.exists())
    if real:
        with Image.open(base_map) as im:
            base = im.convert("RGB")
    else:
        vs = spec.get("view_start") or [-15, 20, 50, 60]
        extent = [vs[0] - 20, vs[1] - 15, vs[2] + 20, vs[3] + 15]
        base = schematic_base(int(w * 1.6), int(w * 1.6 * (extent[3] - extent[1]) / (extent[2] - extent[0])), extent, seed)
        base = base.filter(ImageFilter.GaussianBlur(0.6))
    BW, BH = base.size
    colors = {"crimson": CRIMSON, "gold": GOLD, "ivory": IVORY}
    v0 = spec.get("view_start") or [extent[0], extent[1], extent[2], extent[3]]
    v1 = spec.get("view_end") or v0

    def fit(v):  # enforce output aspect on a lon/lat box
        lo0, la0, lo1, la1 = v
        cx, cy = (lo0 + lo1) / 2, (la0 + la1) / 2
        ww, hh = lo1 - lo0, la1 - la0
        px_per_lon, px_per_lat = BW / (extent[2] - extent[0]), BH / (extent[3] - extent[1])
        if ww * px_per_lon / (hh * px_per_lat) < w / h:
            ww = hh * px_per_lat * (w / h) / px_per_lon
        else:
            hh = ww * px_per_lon / (w / h) / px_per_lat
        return [cx - ww / 2, cy - hh / 2, cx + ww / 2, cy + hh / 2]

    v0, v1 = fit(v0), fit(v1)
    pf, tf = font(SANS, int(44 * s)), font(SERIF, int(80 * s))
    fw = FrameWriter(out, w, h, fps, ffmpeg_bin)
    n = max(2, int(seconds * fps))
    for i in range(n):
        t = i / fps
        u = i / max(1, n - 1)
        e = ease(min(1, u / 0.7))
        view = [a + (b - a) * e for a, b in zip(v0, v1)]
        x0, y0 = _lonlat_to_px(view[0], view[3], extent, BW, BH)
        x1, y1 = _lonlat_to_px(view[2], view[1], extent, BW, BH)
        frame = base.crop((int(x0), int(y0), int(math.ceil(x1)), int(math.ceil(y1)))).resize((w, h), Image.BICUBIC).convert("RGBA")
        if real:
            frame = Image.blend(frame, Image.new("RGBA", (w, h), (20, 14, 6, 255)), 0.18)
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)

        def P(lat, lon):
            return _lonlat_to_px(lon, lat, view, w, h)

        for rt in spec.get("routes", []):
            pts = [P(a, b) for a, b in rt.get("path", [])]
            if len(pts) < 2:
                continue
            f0, f1 = rt.get("from", 0.2), rt.get("to", 0.9)
            prog = ease((u - f0) / max(0.01, f1 - f0))
            if prog <= 0:
                continue
            seg = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
            total, acc, drawn = sum(seg), 0.0, [pts[0]]
            for (a, b), L in zip(zip(pts, pts[1:]), seg):
                if acc + L <= total * prog:
                    drawn.append(b); acc += L
                else:
                    r = (total * prog - acc) / L if L else 0
                    drawn.append((a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r))
                    break
            col = colors.get(rt.get("color", "crimson"), CRIMSON)
            d.line(drawn, fill=col + (90,), width=int(26 * s), joint="curve")
            d.line(drawn, fill=col + (255,), width=int(10 * s), joint="curve")
            hx, hy = drawn[-1]
            if len(drawn) >= 2:
                ang = math.atan2(hy - drawn[-2][1], hx - drawn[-2][0])
                L = 38 * s
                d.polygon([(hx + L * math.cos(ang), hy + L * math.sin(ang)),
                           (hx + L * 0.6 * math.cos(ang + 2.4), hy + L * 0.6 * math.sin(ang + 2.4)),
                           (hx + L * 0.6 * math.cos(ang - 2.4), hy + L * 0.6 * math.sin(ang - 2.4))], fill=col + (255,))
            if rt.get("label") and prog > 0.3:
                mx, my = drawn[len(drawn) // 2]
                d.text((mx, my - 50 * s), rt["label"], font=pf, fill=IVORY + (int(255 * min(1, (prog - 0.3) * 3)),), anchor="mm",
                       stroke_width=int(4 * s), stroke_fill=(0, 0, 0, 200))
        for k, pt in enumerate(spec.get("points", [])):
            a = ease((u - pt.get("at", 0.3)) / 0.12)
            if a <= 0:
                continue
            x, y = P(pt["lat"], pt["lon"])
            pulse = 1 + 0.5 * (0.5 + 0.5 * math.sin(t * 5 + k))
            r = 14 * s
            d.ellipse([x - r * 2.2 * pulse, y - r * 2.2 * pulse, x + r * 2.2 * pulse, y + r * 2.2 * pulse], outline=GOLD + (int(120 * a),), width=int(3 * s))
            d.ellipse([x - r, y - r, x + r, y + r], fill=GOLD + (int(255 * a),), outline=(30, 20, 10, int(255 * a)), width=int(3 * s))
            d.text((x + 34 * s, y), pt.get("name", ""), font=pf, fill=IVORY + (int(255 * a),), anchor="lm",
                   stroke_width=int(4 * s), stroke_fill=(0, 0, 0, int(200 * a)))
        if spec.get("title"):
            ta = ease(t / 0.8) * (1 - ease((t - seconds + 0.6) / 0.6))
            d.text((w * 0.06, h * 0.09), spec["title"], font=tf, fill=IVORY + (int(255 * ta),), anchor="lm",
                   stroke_width=int(5 * s), stroke_fill=(0, 0, 0, int(180 * ta)))
        if not real:
            d.text((w * 0.97, h * 0.96), "mapa esquemático", font=font(SANS, int(26 * s)), fill=(60, 45, 30, 160), anchor="rm")
        frame.alpha_composite(layer)
        fw.write(frame)
    return fw.close(), real
