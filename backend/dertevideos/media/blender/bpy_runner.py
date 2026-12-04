"""DerteVideos controlled Blender template — executed INSIDE Blender (bpy), headless.

    blender -b --factory-startup -noaudio --disable-autoexec -t N --python-exit-code 3 -P bpy_runner.py -- job.json

The job file is pure DATA produced and validated by dertevideos.media.blender.spec (no code from the AI is
ever executed). Only whitelisted primitives, presets, materials, lights, cameras and keyframes are built;
model files come only from paths the engine resolved from the user's library. Compatible with Blender 3.x/4.x.

Outputs in job["outdir"]: sketch.png (mode sketch), frames/f_####.png (mode render), scene.blend, scene.glb.
Progress lines on stdout:  DVSTAGE <text> | DVFRAME <i> <n> | DVDONE <json>
"""
import json
import math
import os
import sys
import time

import bpy
from mathutils import Vector

ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
JOB = json.load(open(ARGV[0], encoding="utf-8"))
OUT = JOB["outdir"]
FPS = int(JOB["fps"])
NFRAMES = max(1, int(round(JOB["duration_s"] * FPS)))
T0 = time.time()


def say(*a):
    print(*a, flush=True)


def hex_rgba(h, a=1.0):
    h = (h or "#808080").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    lin = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731  sRGB → linear
    return (lin(r), lin(g), lin(b), a)


def frame_of(t):
    return 1 + int(round(max(0.0, min(JOB["duration_s"], t)) * FPS))


def set_input(node, names, value):
    for n in names:
        if n in node.inputs:
            node.inputs[n].default_value = value
            return True
    return False


# ------------------------------------------------------------------ scene reset
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = FPS
scene.frame_start, scene.frame_end = 1, NFRAMES
scene.render.resolution_x, scene.render.resolution_y = JOB["resolution"]
scene.render.resolution_percentage = 100
MAT_CACHE = {}


def material(spec, name):
    spec = spec or {}
    key = json.dumps(spec, sort_keys=True)
    if key in MAT_CACHE:
        return MAT_CACHE[key]
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    set_input(bsdf, ["Base Color"], hex_rgba(spec.get("color", "#9a8f80")))
    set_input(bsdf, ["Roughness"], float(spec.get("roughness", 0.6)))
    set_input(bsdf, ["Metallic"], float(spec.get("metallic", 0.0)))
    if spec.get("transmission"):
        set_input(bsdf, ["Transmission Weight", "Transmission"], float(spec["transmission"]))
    if spec.get("emission"):
        set_input(bsdf, ["Emission Color", "Emission"], hex_rgba(spec["emission"]))
        set_input(bsdf, ["Emission Strength"], float(spec.get("emission_strength", 1.0)))
    if spec.get("texture_path"):
        try:
            img = bpy.data.images.load(spec["texture_path"])
            tex = m.node_tree.nodes.new("ShaderNodeTexImage")
            tex.image = img
            m.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        except Exception as e:  # noqa: BLE001
            say("DVWARN textura no cargada:", type(e).__name__)
    MAT_CACHE[key] = m
    return m


def assign(obj, mat):
    if obj.type in ("MESH", "CURVE", "FONT"):
        obj.data.materials.clear()
        obj.data.materials.append(mat)


def new_mesh(shape, loc, size=1.0):
    ops = {"cube": lambda: bpy.ops.mesh.primitive_cube_add(size=size, location=loc),
           "sphere": lambda: bpy.ops.mesh.primitive_uv_sphere_add(radius=size / 2, location=loc, segments=32, ring_count=16),
           "ico": lambda: bpy.ops.mesh.primitive_ico_sphere_add(radius=size / 2, location=loc, subdivisions=2),
           "cylinder": lambda: bpy.ops.mesh.primitive_cylinder_add(radius=size / 2, depth=size, location=loc, vertices=32),
           "cone": lambda: bpy.ops.mesh.primitive_cone_add(radius1=size / 2, depth=size, location=loc, vertices=32),
           "prism": lambda: bpy.ops.mesh.primitive_cylinder_add(radius=size / 2, depth=size, location=loc, vertices=3),
           "plane": lambda: bpy.ops.mesh.primitive_plane_add(size=size, location=loc),
           "torus": lambda: bpy.ops.mesh.primitive_torus_add(major_radius=size / 2, minor_radius=size / 8, location=loc)}
    ops[shape]()
    o = bpy.context.active_object
    if shape in ("sphere", "ico", "cylinder", "cone", "torus"):
        bpy.ops.object.shade_smooth()
    return o


def group(name, loc):
    e = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(e)
    e.location = loc
    return e


def parent_to(child, par):
    child.parent = par
    child.location = Vector(child.location) - Vector(par.location)


def part(shape, par, rel, scale, mat):
    o = new_mesh(shape, Vector(par.location) + Vector(rel))
    o.scale = scale
    assign(o, mat)
    parent_to(o, par)
    return o


# ------------------------------------------------------------------ presets (stylised, procedural)
def build_preset(o, root):
    p, m = o["preset"], material(o.get("material"), o["id"])
    stone = m
    if p == "column":
        part("cylinder", root, (0, 0, 1.5), (0.5, 0.5, 3.0), stone)
        part("cube", root, (0, 0, 0.1), (0.75, 0.75, 0.2), stone)
        part("cube", root, (0, 0, 3.1), (0.75, 0.75, 0.2), stone)
    elif p == "arch":
        for x in (-1.2, 1.2):
            part("cylinder", root, (x, 0, 1.5), (0.45, 0.45, 3.0), stone)
        part("cube", root, (0, 0, 3.2), (3.4, 0.6, 0.4), stone)
    elif p == "wall":
        part("cube", root, (0, 0, 1.0), (4.0, 0.4, 2.0), stone)
    elif p == "temple":
        part("cube", root, (0, 0, 0.2), (7.0, 4.4, 0.4), stone)
        part("cube", root, (0, 0, 0.5), (6.4, 3.8, 0.2), stone)
        for i in range(6):
            for y in (-1.5, 1.5):
                part("cylinder", root, (-2.75 + i * 1.1, y, 2.0), (0.5, 0.5, 2.8), stone)
        part("cube", root, (0, 0, 3.55), (6.6, 4.0, 0.3), stone)
        roof = part("prism", root, (0, 0, 4.2), (2.3, 6.6, 1.0), stone)
        roof.rotation_euler = (0, math.radians(90), 0)
    elif p == "tower":
        part("cylinder", root, (0, 0, 3.0), (2.0, 2.0, 6.0), stone)
        part("cone", root, (0, 0, 6.9), (2.4, 2.4, 1.8), material({"color": "#6b3b2a", "roughness": 0.8}, "roof"))
    elif p == "house":
        part("cube", root, (0, 0, 1.0), (3.0, 2.4, 2.0), stone)
        roof = part("prism", root, (0, 0, 2.5), (1.8, 3.2, 1.0), material({"color": "#7a3a25", "roughness": 0.8}, "roof"))
        roof.rotation_euler = (0, math.radians(90), math.radians(90))
    elif p == "tree":
        part("cylinder", root, (0, 0, 1.0), (0.3, 0.3, 2.0), material({"color": "#5a3d22"}, "bark"))
        part("ico", root, (0, 0, 2.6), (2.0, 2.0, 2.2), material({"color": o.get("material", {}).get("color", "#3f6b2f"), "roughness": 0.9}, "leaves"))
    elif p == "rock":
        r = part("ico", root, (0, 0, 0.4), (1.4, 1.1, 0.8), stone)
        r.rotation_euler = (0.3, 0.2, 0.7)
    elif p == "mountain":
        part("cone", root, (0, 0, 2.5), (8.0, 8.0, 5.0), stone)
    elif p == "road":
        part("plane", root, (0, 0, 0.01), (2.0, 20.0, 1.0), stone)
    elif p == "river":
        part("plane", root, (0, 0, 0.02), (4.0, 30.0, 1.0), material({"color": "#2f5d7c", "roughness": 0.1, "metallic": 0.1}, "water"))
    elif p == "ship":
        part("cube", root, (0, 0, 0.5), (5.0, 1.6, 0.8), stone)
        part("cylinder", root, (0, 0, 2.5), (0.15, 0.15, 3.6), material({"color": "#5a3d22"}, "mast"))
        part("plane", root, (0, 0.05, 2.8), (2.4, 1.0, 2.0), material({"color": "#e8dcc4"}, "sail")).rotation_euler = (math.radians(90), 0, 0)


def build_character(o, root):
    c = o.get("character") or {}
    h = float(c.get("height", 1.8)) / 1.8
    body = material({"color": c.get("body_color", "#7a2e1f"), "roughness": 0.8}, o["id"] + "_body")
    skin = material({"color": c.get("skin_color", "#c89a78"), "roughness": 0.6}, o["id"] + "_skin")
    parts = {"torso": part("cylinder", root, (0, 0, 1.15 * h), (0.42 * h, 0.28 * h, 0.7 * h), body),
             "head": part("sphere", root, (0, 0, 1.72 * h), (0.3 * h, 0.3 * h, 0.34 * h), skin)}
    for side, x in (("l", -0.12), ("r", 0.12)):
        leg = part("cylinder", root, (x * h, 0, 0.42 * h), (0.14 * h, 0.14 * h, 0.8 * h), body)
        arm = part("cylinder", root, (x * 2.4 * h, 0, 1.15 * h), (0.1 * h, 0.1 * h, 0.65 * h), skin)
        parts["leg_" + side], parts["arm_" + side] = leg, arm
    acc = c.get("accessory", "none")
    if acc == "helmet":
        part("sphere", root, (0, 0, 1.8 * h), (0.34 * h, 0.34 * h, 0.22 * h), material({"color": "#b08d57", "metallic": 0.9, "roughness": 0.35}, "helmet"))
    elif acc == "crown":
        part("torus", root, (0, 0, 1.92 * h), (0.32 * h, 0.32 * h, 0.5 * h), material({"color": "#d4af37", "metallic": 1.0, "roughness": 0.25}, "crown"))
    elif acc == "hat":
        part("cylinder", root, (0, 0, 1.95 * h), (0.5 * h, 0.5 * h, 0.08 * h), material({"color": "#3a2a1a"}, "hat"))
    pose = c.get("pose", "stand")
    if pose == "raise_arm":
        parts["arm_r"].rotation_euler = (0, math.radians(-150), 0)
    if pose == "walk" or (o.get("animation") or {}).get("type") == "walk":
        speed = float((o.get("animation") or {}).get("speed", 1.0))
        step = max(2, int(FPS / (1.6 * speed)))
        for f in range(1, NFRAMES + 2, step):
            ph = ((f - 1) // step) % 2
            a = math.radians(25 if ph else -25)
            for key, sign in (("leg_l", 1), ("leg_r", -1), ("arm_l", -1), ("arm_r", 1)):
                parts[key].rotation_euler = (a * sign, 0, 0)
                parts[key].keyframe_insert("rotation_euler", frame=f)


def import_model(o, root):
    path = o["model_path"]
    ext = os.path.splitext(path)[1].lower()
    before = set(bpy.data.objects)
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=path)
        else:
            bpy.ops.import_scene.obj(filepath=path)
    new = [x for x in bpy.data.objects if x not in before]
    roots = [x for x in new if x.parent is None]
    for x in roots:
        x.parent = root
    # normalise size to the requested height (models come in arbitrary units)
    mins, maxs = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    bpy.context.view_layer.update()
    for x in new:
        if x.type == "MESH":
            for c in x.bound_box:
                w = x.matrix_world @ Vector(c)
                mins = Vector(map(min, mins, w))
                maxs = Vector(map(max, maxs, w))
    height = maxs.z - mins.z
    target = float(o.get("height", 2.0))
    if height > 1e-6 and target > 0:
        f = target / height
        for x in roots:
            x.scale = Vector(x.scale) * f
            x.location = (Vector(x.location) - Vector((0, 0, mins.z))) * f
    if o.get("material", {}).get("override"):
        m = material(o["material"], o["id"])
        for x in new:
            assign(x, m)
    say("DVSTAGE modelo importado", os.path.basename(path), len(new), "objetos")


def build_object(o):
    loc = tuple(o.get("location", (0, 0, 0)))
    kind = o["kind"]
    if kind == "primitive":
        ob = new_mesh(o["shape"], loc)
        assign(ob, material(o.get("material"), o["id"]))
        root = ob
    elif kind == "text":
        bpy.ops.object.text_add(location=loc)
        root = bpy.context.active_object
        root.data.body = o.get("text", "")[:80]
        root.data.extrude = 0.05
        root.data.align_x = "CENTER"
        assign(root, material(o.get("material") or {"color": "#f5f5f7", "emission": "#f5f5f7", "emission_strength": 0.6}, o["id"]))
    elif kind == "terrain":
        root = new_mesh("plane", loc)
        size = o.get("size", [40, 40])
        root.scale = (size[0], size[1], 1)
        assign(root, material(o.get("material") or {"color": "#7c6a4f", "roughness": 0.95}, o["id"]))
    else:
        root = group(o["id"], loc)
        if kind == "preset":
            build_preset(o, root)
        elif kind == "character":
            build_character(o, root)
        elif kind == "model":
            import_model(o, root)
    root.name = o["id"]
    root.rotation_euler = tuple(math.radians(a) for a in o.get("rotation", (0, 0, 0)))
    sc = o.get("scale", 1.0)
    root.scale = (sc, sc, sc) if isinstance(sc, (int, float)) else tuple(sc)
    for k in o.get("keys", []):
        f = frame_of(k["t"])
        for prop, attr in (("location", "location"), ("rotation", "rotation_euler"), ("scale", "scale")):
            if prop in k:
                v = k[prop]
                if prop == "rotation":
                    v = [math.radians(a) for a in v]
                elif prop == "scale" and isinstance(v, (int, float)):
                    v = (v, v, v)
                setattr(root, attr, v)
                root.keyframe_insert(attr, frame=f)
    an = o.get("animation") or {}
    if an.get("type") == "spin":
        root.rotation_euler[2] = 0
        root.keyframe_insert("rotation_euler", index=2, frame=1)
        root.rotation_euler[2] = math.radians(360 * float(an.get("speed", 0.25)) * JOB["duration_s"])
        root.keyframe_insert("rotation_euler", index=2, frame=NFRAMES)
    elif an.get("type") == "bob":
        z = root.location[2]
        for f in range(1, NFRAMES + 1, max(2, FPS // 4)):
            root.location[2] = z + 0.15 * math.sin(f / FPS * 2 * math.pi * float(an.get("speed", 0.5)))
            root.keyframe_insert("location", index=2, frame=f)
    return root


# ------------------------------------------------------------------ build
say("DVSTAGE construyendo escena")
world = bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
w = JOB.get("world", {})
if w.get("sky"):
    try:
        sky = world.node_tree.nodes.new("ShaderNodeTexSky")
        sky.sun_elevation = math.radians(float(w.get("sun_elevation", 25)))
        world.node_tree.links.new(sky.outputs["Color"], bg.inputs["Color"])
    except Exception:  # noqa: BLE001
        bg.inputs["Color"].default_value = hex_rgba(w.get("color", "#9fb4c8"))
else:
    bg.inputs["Color"].default_value = hex_rgba(w.get("color", "#1a1d24"))
bg.inputs["Strength"].default_value = float(w.get("strength", 1.0))

for o in JOB.get("objects", []):
    try:
        build_object(o)
    except Exception as e:  # noqa: BLE001
        say("DVWARN objeto omitido", o.get("id"), type(e).__name__, str(e)[:120])

for i, li in enumerate(JOB.get("lights", [])):
    ld = bpy.data.lights.new(f"light{i}", li["type"])
    ld.color = hex_rgba(li.get("color", "#fff4e0"))[:3]
    ld.energy = float(li.get("energy", 3.0 if li["type"] == "SUN" else 800))
    if li["type"] == "AREA":
        ld.size = float(li.get("size", 4.0))
    lo = bpy.data.objects.new(f"light{i}", ld)
    scene.collection.objects.link(lo)
    lo.location = li.get("location", (4, -4, 8))
    tgt = Vector(li.get("look_at", (0, 0, 0)))
    lo.rotation_euler = (tgt - Vector(lo.location)).to_track_quat("-Z", "Y").to_euler()

cam_spec = JOB["camera"]
cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
scene.collection.objects.link(cam)
scene.camera = cam
cam.data.lens = float(cam_spec.get("lens", 35))
cam.data.clip_end = 1000
target = group("CamTarget", (0, 0, 0))
tc = cam.constraints.new("TRACK_TO")
tc.target, tc.track_axis, tc.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"
for k in cam_spec["keys"]:
    f = frame_of(k["t"])
    cam.location = k["location"]
    cam.keyframe_insert("location", frame=f)
    target.location = k.get("look_at", (0, 0, 1))
    target.keyframe_insert("location", frame=f)
if cam_spec.get("dof_distance"):
    cam.data.dof.use_dof = True
    cam.data.dof.focus_distance = float(cam_spec["dof_distance"])
    cam.data.dof.aperture_fstop = float(cam_spec.get("fstop", 2.8))
for ob in bpy.data.objects:              # smooth camera/object motion
    ad = ob.animation_data
    if ad and ad.action:
        for fc in ad.action.fcurves:
            for kp in fc.keyframe_points:
                kp.interpolation = "BEZIER"

# ------------------------------------------------------------------ render settings
r = JOB["render"]
scene.render.engine = "CYCLES"
cy = scene.cycles
cy.samples = int(r["samples"])
cy.use_adaptive_sampling = True
try:
    cy.use_denoising = bool(getattr(bpy.app.build_options, "openimagedenoise", False))
    if cy.use_denoising:
        cy.denoiser = "OPENIMAGEDENOISE"
except Exception:  # noqa: BLE001
    cy.use_denoising = False
cy.max_bounces = int(r.get("bounces", 4))
device = r.get("device", "CPU")
cy.device = "CPU"
if device == "GPU":
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
            try:
                prefs.compute_device_type = kind
                prefs.get_devices()
                if any(d.type == kind for d in prefs.devices):
                    for d in prefs.devices:
                        d.use = d.type == kind
                    cy.device = "GPU"
                    say("DVSTAGE GPU", kind)
                    break
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
scene.render.threads_mode = "FIXED"
scene.render.threads = int(r.get("threads", 2))
vs = scene.view_settings
for vt in ("AgX", "Filmic"):
    try:
        vs.view_transform = vt
        break
    except Exception:  # noqa: BLE001
        continue
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"


def on_write(sc, *_):
    say("DVFRAME", sc.frame_current - sc.frame_start + 1, NFRAMES)


if JOB["mode"] == "sketch":
    scene.frame_set(frame_of(JOB["duration_s"] * float(JOB.get("sketch_at", 0.5))))
    scene.render.filepath = os.path.join(OUT, "sketch.png")
    say("DVSTAGE boceto")
    t = time.time()
    bpy.ops.render.render(write_still=True)
    say("DVDONE", json.dumps({"mode": "sketch", "seconds_per_frame": round(time.time() - t, 3), "blender": bpy.app.version_string}))
else:
    os.makedirs(os.path.join(OUT, "frames"), exist_ok=True)
    scene.render.filepath = os.path.join(OUT, "frames", "f_")
    bpy.app.handlers.render_write.append(on_write)
    say("DVSTAGE renderizando", NFRAMES, "fotogramas")
    t = time.time()
    bpy.ops.render.render(animation=True)
    elapsed = time.time() - t
    if JOB.get("save_blend"):
        try:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "scene.blend"), compress=True)
        except Exception as e:  # noqa: BLE001
            say("DVWARN .blend no guardado", type(e).__name__)
    if JOB.get("export_glb"):
        try:
            bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, "scene.glb"), export_format="GLB", export_animations=True)
        except Exception as e:  # noqa: BLE001
            say("DVWARN glb no exportado", type(e).__name__)
    say("DVDONE", json.dumps({"mode": "render", "frames": NFRAMES, "seconds": round(elapsed, 2), "blender": bpy.app.version_string}))
