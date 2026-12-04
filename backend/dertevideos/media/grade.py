"""Colour grading: procedurally generated 3D LUTs (.cube, 33³) applied with
FFmpeg lut3d, plus restrained film finishing (vignette, fine grain)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

GRADES = {
    "neutral": "Curva fílmica suave, contraste moderado",
    "warm_epic": "Cálido dorado en altas luces, sombras profundas (épico/histórico)",
    "teal_orange": "Sombras verdeazuladas, pieles cálidas (cinematográfico moderno)",
    "cold_dramatic": "Frío desaturado, contraste alto (tensión, derrota, invierno)",
    "archive_sepia": "Sepia de archivo con negros levantados (pasado lejano, documentos)",
    "night_blue": "Noche azulada con altas luces contenidas",
}


def _filmic(x: np.ndarray, contrast: float = 1.0) -> np.ndarray:
    # smooth S-curve around mid grey; keeps 0 and 1 fixed
    k = 4.0 * contrast
    y = 1 / (1 + np.exp(-k * (x - 0.5)))
    lo, hi = 1 / (1 + np.exp(k * 0.5)), 1 / (1 + np.exp(-k * 0.5))
    return (y - lo) / (hi - lo)


def _transform(rgb: np.ndarray, grade: str) -> np.ndarray:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if grade == "warm_epic":
        out = np.stack([r * 1.06 + 0.02 * luma, g * 1.0, b * 0.88], -1)
        out = _filmic(out, 1.15)
        out = out * (1 - 0.06) + 0.06 * luma[..., None] * np.array([1.05, 0.95, 0.8])
    elif grade == "teal_orange":
        sh = (1 - luma)[..., None] ** 2
        hi = luma[..., None] ** 2
        out = rgb + sh * np.array([-0.06, 0.02, 0.07]) + hi * np.array([0.07, 0.02, -0.06])
        out = _filmic(out, 1.1)
    elif grade == "cold_dramatic":
        sat = 0.72
        out = luma[..., None] + (rgb - luma[..., None]) * sat
        out = out * np.array([0.94, 1.0, 1.08])
        out = _filmic(out, 1.3)
    elif grade == "archive_sepia":
        sep = np.stack([luma * 1.07, luma * 0.94, luma * 0.76], -1)
        out = 0.85 * sep + 0.15 * rgb
        out = 0.06 + out * 0.9
        out = _filmic(out, 0.9)
    elif grade == "night_blue":
        out = (luma[..., None] * 0.6 + rgb * 0.4) * np.array([0.85, 0.95, 1.15])
        out = _filmic(out * 0.92, 1.1)
    else:
        out = _filmic(rgb, 1.0)
    return np.clip(out, 0, 1)


def write_cube(grade: str, path: Path, size: int = 33) -> Path:
    if grade not in GRADES:
        grade = "neutral"
    ax = np.linspace(0, 1, size)
    # .cube order: red changes fastest
    b, g, r = np.meshgrid(ax, ax, ax, indexing="ij")
    rgb = np.stack([r, g, b], -1).reshape(-1, 3)
    out = _transform(rgb, grade)
    lines = [f'TITLE "DerteVideos {grade}"', f"LUT_3D_SIZE {size}", "DOMAIN_MIN 0 0 0", "DOMAIN_MAX 1 1 1"]
    lines += [f"{x:.6f} {y:.6f} {z:.6f}" for x, y, z in out]
    path.write_text("\n".join(lines) + "\n")
    return path


def finishing_filters(cube_name: str, *, vignette: bool = True, grain: int = 4) -> str:
    """Filter chain fragment. `cube_name` must be a file in the ffmpeg cwd."""
    f = [f"lut3d={cube_name}:interp=tetrahedral"]
    if vignette:
        f.append("vignette=angle=PI/5:mode=forward")
    if grain:
        f.append(f"noise=alls={grain}:allf=t")
    return ",".join(f)
