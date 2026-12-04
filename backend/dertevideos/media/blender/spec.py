"""Scene specification for the controlled Blender template: JSON schema for the AI planner and a strict
validator/normaliser. Everything is clamped and whitelisted; file paths never come from the AI — model
and texture references are library ids that the engine resolves and checks for ownership."""
from __future__ import annotations

import re

SHAPES = ["cube", "sphere", "ico", "cylinder", "cone", "prism", "plane", "torus"]
PRESETS = ["column", "arch", "wall", "temple", "tower", "house", "tree", "rock", "mountain", "road", "river", "ship"]
KINDS = ["primitive", "preset", "character", "terrain", "text", "model"]
LIGHTS = ["SUN", "AREA", "POINT", "SPOT"]
MODEL_EXT = (".glb", ".gltf", ".fbx", ".obj")
MAX_OBJECTS, MAX_KEYS, MAX_LIGHTS = 80, 40, 8

N = {"type": "number"}
V3 = {"type": "array", "items": N}
S = {"type": "string"}
MAT = {"type": "object", "properties": {"color": S, "roughness": N, "metallic": N, "emission": S, "emission_strength": N,
                                        "transmission": N, "texture_asset": S, "override": {"type": "boolean"}}}
KEY = {"type": "object", "properties": {"t": N, "location": V3, "rotation": V3, "scale": V3}}
SCHEMA = {"type": "object", "properties": {
    "title": S,
    "world": {"type": "object", "properties": {"color": S, "strength": N, "sky": {"type": "boolean"}, "sun_elevation": N}},
    "camera": {"type": "object", "properties": {
        "lens": N, "dof_distance": N, "fstop": N,
        "keys": {"type": "array", "items": {"type": "object", "properties": {"t": N, "location": V3, "look_at": V3}}}}},
    "lights": {"type": "array", "items": {"type": "object", "properties": {
        "type": {"type": "string", "enum": LIGHTS}, "location": V3, "look_at": V3, "color": S, "energy": N, "size": N}}},
    "objects": {"type": "array", "items": {"type": "object", "properties": {
        "id": S, "kind": {"type": "string", "enum": KINDS}, "shape": {"type": "string", "enum": SHAPES},
        "preset": {"type": "string", "enum": PRESETS}, "model_asset": S, "text": S, "height": N,
        "location": V3, "rotation": V3, "scale": N, "size": V3, "material": MAT,
        "character": {"type": "object", "properties": {"body_color": S, "skin_color": S, "height": N,
                                                         "accessory": {"type": "string", "enum": ["none", "helmet", "crown", "hat"]},
                                                         "pose": {"type": "string", "enum": ["stand", "walk", "raise_arm"]}}},
        "animation": {"type": "object", "properties": {"type": {"type": "string", "enum": ["none", "spin", "bob", "walk"]}, "speed": N}},
        "keys": {"type": "array", "items": KEY}}}},
}}


class SpecError(ValueError):
    pass


def _f(x, lo, hi, default):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return default
    if x != x:      # NaN
        return default
    return max(lo, min(hi, x))


def _v3(v, lo=-500, hi=500, default=(0.0, 0.0, 0.0)):
    if not isinstance(v, (list, tuple)) or len(v) < 3:
        return list(default)
    return [_f(v[i], lo, hi, default[i]) for i in range(3)]


def _hex(c, default="#888888"):
    return c if isinstance(c, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}|#?[0-9a-fA-F]{3}", c) else default


def _mat(m, resolve_texture):
    m = m if isinstance(m, dict) else {}
    out = {"color": _hex(m.get("color"), "#9a8f80"), "roughness": _f(m.get("roughness"), 0, 1, 0.6),
           "metallic": _f(m.get("metallic"), 0, 1, 0.0)}
    if m.get("emission"):
        out["emission"] = _hex(m["emission"], "#ffffff")
        out["emission_strength"] = _f(m.get("emission_strength"), 0, 50, 1.0)
    if m.get("transmission"):
        out["transmission"] = _f(m["transmission"], 0, 1, 0.0)
    if m.get("texture_asset"):
        p = resolve_texture(str(m["texture_asset"]))
        if p:
            out["texture_path"] = p
    if m.get("override"):
        out["override"] = True
    return out


def normalise(raw: dict, *, duration_s: float, fps: int, resolution: tuple[int, int], resolve_model, resolve_texture) -> dict:
    """Turn the AI's spec into a safe job. Unknown fields are dropped; bad values are clamped."""
    if not isinstance(raw, dict):
        raise SpecError("especificación vacía")
    dur = _f(duration_s, 0.5, 20.0, 4.0)
    objs = []
    for i, o in enumerate((raw.get("objects") or [])[:MAX_OBJECTS]):
        if not isinstance(o, dict) or o.get("kind") not in KINDS:
            continue
        ob = {"id": re.sub(r"[^\w\-]", "_", str(o.get("id") or f"obj{i}"))[:40] or f"obj{i}", "kind": o["kind"],
              "location": _v3(o.get("location")), "rotation": _v3(o.get("rotation"), -3600, 3600),
              "scale": _f(o.get("scale"), 0.01, 100, 1.0), "material": _mat(o.get("material"), resolve_texture)}
        if o["kind"] == "primitive":
            ob["shape"] = o.get("shape") if o.get("shape") in SHAPES else "cube"
        elif o["kind"] == "preset":
            if o.get("preset") not in PRESETS:
                continue
            ob["preset"] = o["preset"]
        elif o["kind"] == "character":
            c = o.get("character") if isinstance(o.get("character"), dict) else {}
            ob["character"] = {"body_color": _hex(c.get("body_color"), "#7a2e1f"), "skin_color": _hex(c.get("skin_color"), "#c89a78"),
                               "height": _f(c.get("height"), 0.5, 3.0, 1.8),
                               "accessory": c.get("accessory") if c.get("accessory") in ("none", "helmet", "crown", "hat") else "none",
                               "pose": c.get("pose") if c.get("pose") in ("stand", "walk", "raise_arm") else "stand"}
        elif o["kind"] == "terrain":
            sz = o.get("size") or [40, 40]
            ob["size"] = [_f(sz[0] if len(sz) > 0 else 40, 1, 500, 40), _f(sz[1] if len(sz) > 1 else 40, 1, 500, 40)]
        elif o["kind"] == "text":
            ob["text"] = str(o.get("text", ""))[:80]
        elif o["kind"] == "model":
            p = resolve_model(str(o.get("model_asset") or ""))
            if not p:
                continue                                   # unknown / foreign / unsupported model: skipped, never guessed
            ob["model_path"] = p
            ob["height"] = _f(o.get("height"), 0.05, 200, 2.0)
        an = o.get("animation") if isinstance(o.get("animation"), dict) else {}
        if an.get("type") in ("spin", "bob", "walk"):
            ob["animation"] = {"type": an["type"], "speed": _f(an.get("speed"), 0.05, 5, 0.5)}
        keys = []
        for k in (o.get("keys") or [])[:MAX_KEYS]:
            if not isinstance(k, dict):
                continue
            kk = {"t": _f(k.get("t"), 0, dur, 0)}
            for p in ("location", "rotation"):
                if p in k:
                    kk[p] = _v3(k[p], -3600 if p == "rotation" else -500, 3600 if p == "rotation" else 500)
            if "scale" in k:
                kk["scale"] = _f(k["scale"][0] if isinstance(k["scale"], list) and k["scale"] else k["scale"], 0.01, 100, 1)
            keys.append(kk)
        ob["keys"] = keys
        objs.append(ob)
    if not objs:
        raise SpecError("la escena no contiene ningún objeto válido")
    cam = raw.get("camera") if isinstance(raw.get("camera"), dict) else {}
    ckeys = [{"t": _f(k.get("t"), 0, dur, 0), "location": _v3(k.get("location"), default=(8, -10, 4)),
              "look_at": _v3(k.get("look_at"), default=(0, 0, 1))} for k in (cam.get("keys") or [])[:MAX_KEYS] if isinstance(k, dict)]
    if not ckeys:
        ckeys = [{"t": 0, "location": [9, -11, 4], "look_at": [0, 0, 1]}, {"t": dur, "location": [6, -9, 3.5], "look_at": [0, 0, 1]}]
    lights = [{"type": li["type"], "location": _v3(li.get("location"), default=(6, -6, 10)), "look_at": _v3(li.get("look_at")),
               "color": _hex(li.get("color"), "#fff4e0"), "energy": _f(li.get("energy"), 0, 5000, 3.0 if li["type"] == "SUN" else 800),
               "size": _f(li.get("size"), 0.1, 50, 4)}
              for li in (raw.get("lights") or [])[:MAX_LIGHTS] if isinstance(li, dict) and li.get("type") in LIGHTS]
    if not lights:
        lights = [{"type": "SUN", "location": [6, -6, 10], "look_at": [0, 0, 0], "color": "#fff1d6", "energy": 3.5, "size": 1}]
    w = raw.get("world") if isinstance(raw.get("world"), dict) else {}
    return {"duration_s": dur, "fps": int(max(6, min(60, fps))), "resolution": [int(resolution[0]), int(resolution[1])],
            "world": {"color": _hex(w.get("color"), "#1a1d24"), "strength": _f(w.get("strength"), 0, 10, 1.0),
                      "sky": bool(w.get("sky")), "sun_elevation": _f(w.get("sun_elevation"), -10, 90, 25)},
            "camera": {"lens": _f(cam.get("lens"), 12, 200, 35), "keys": sorted(ckeys, key=lambda k: k["t"]),
                       **({"dof_distance": _f(cam["dof_distance"], 0.1, 500, 10), "fstop": _f(cam.get("fstop"), 0.8, 22, 2.8)}
                          if cam.get("dof_distance") else {})},
            "lights": lights, "objects": objs, "title": str(raw.get("title", ""))[:120]}
