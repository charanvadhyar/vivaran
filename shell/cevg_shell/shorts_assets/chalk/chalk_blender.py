import os
# Chalk, the Vivaran host, built procedurally in Blender (4.2). Run:
#   blender -b -P chalk.py -- <out_dir> <pose[,pose...]> [size] [samples]
import bpy, bmesh, math, sys
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = argv[0] if argv else "/tmp/chalk"
POSES = (argv[1] if len(argv) > 1 else "hello").split(",")
SIZE = int(argv[2]) if len(argv) > 2 else 720
SAMPLES = int(argv[3]) if len(argv) > 3 else 48

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "CYCLES"; sc.cycles.device = "CPU"; sc.cycles.samples = SAMPLES
sc.cycles.use_denoising = True; sc.render.film_transparent = True
sc.render.resolution_x = sc.render.resolution_y = SIZE
sc.view_settings.view_transform = "Standard"; sc.view_settings.exposure = -0.9

def hexcol(h, a=1.0):
    h = h.lstrip("#"); c = [int(h[i:i+2], 16) / 255 for i in (0, 2, 4)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c] + [a]

def mat(name, color, rough=0.5, sss=0.0, emit=0.0, coat=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = hexcol(color); b.inputs["Roughness"].default_value = rough
    if sss: b.inputs["Subsurface Weight"].default_value = sss; b.inputs["Subsurface Radius"].default_value = (0.3, 0.2, 0.15)
    if emit: b.inputs["Emission Color"].default_value = hexcol(color); b.inputs["Emission Strength"].default_value = emit
    if coat: b.inputs["Coat Weight"].default_value = coat
    return m

M = {"body": mat("body", "#f1f2f6", 0.55, 0.12), "scarf": mat("scarf", "#C6F432", 0.85), "eye": mat("eye", "#16171c", 0.12, coat=1.0),
     "hl": mat("hl", "#ffffff", 0.2, emit=3.0), "cheek": mat("cheek", "#f4a593", 0.7), "mouth": mat("mouth", "#2a1414", 0.6),
     "tongue": mat("tongue", "#e2725b", 0.5), "foot": mat("foot", "#d9dbe3", 0.6), "brow": mat("brow", "#2b2d36", 0.6)}

# Knit ribs on the scarf: a wave texture as bump
st = M["scarf"].node_tree; wv = st.nodes.new("ShaderNodeTexWave"); wv.wave_type = "BANDS"; wv.inputs["Scale"].default_value = 18
bp = st.nodes.new("ShaderNodeBump"); bp.inputs["Strength"].default_value = 0.35
st.links.new(wv.outputs["Fac"], bp.inputs["Height"]); st.links.new(bp.outputs["Normal"], st.nodes["Principled BSDF"].inputs["Normal"])

def smooth(o, levels=2):
    for p in o.data.polygons: p.use_smooth = True
    md = o.modifiers.new("sub", "SUBSURF"); md.levels = levels; md.render_levels = levels
    return o

def sphere(name, loc, scale, m, seg=32, parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=seg // 2, location=loc)
    o = bpy.context.object; o.name = name; o.scale = scale; o.data.materials.append(M[m]); smooth(o, 1)
    if parent: o.parent = parent; o.matrix_parent_inverse = parent.matrix_world.inverted()
    return o

# --- body: a gumdrop with a flat base
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, location=(0, 0, 1.1))
body = bpy.context.object; body.name = "body"; body.scale = (1.0, 0.86, 1.1)
bm = bmesh.new(); bm.from_mesh(body.data)
for v in bm.verts:
    if v.co.z < -0.62: v.co.z = -0.62 + (v.co.z + 0.62) * 0.15
bm.to_mesh(body.data); bm.free()
body.data.materials.append(M["body"]); smooth(body, 2)

def surface_y(x, z):  # front surface of the body ellipsoid at (x, z)
    d = 1 - x * x - ((z - 1.1) / 1.1) ** 2
    return -0.86 * math.sqrt(max(d, 0.0))

# --- face
face = {}
for side in (-1, 1):
    x = 0.33 * side; z = 1.36
    face[f"eye{side}"] = sphere(f"eye{side}", (x, surface_y(x, z) + 0.035, z), (0.13, 0.06, 0.155), "eye")
    face[f"hl{side}"] = sphere(f"hl{side}", (x + 0.045, surface_y(x, z) - 0.03, z + 0.06), (0.04, 0.02, 0.04), "hl", 16)
    face[f"lid{side}"] = sphere(f"lid{side}", (x, surface_y(x, z) - 0.01, z), (0.15, 0.06, 0.03), "brow", 16)
    face[f"brow{side}"] = sphere(f"brow{side}", (x, surface_y(x, 1.62) + 0.01, 1.62), (0.11, 0.035, 0.028), "brow", 16)
    face[f"cheek{side}"] = sphere(f"cheek{side}", (0.55 * side, surface_y(0.55, 1.13) + 0.005, 1.13), (0.11, 0.03, 0.07), "cheek", 16)

def mouth_curve(name, pts, depth=0.022):
    cu = bpy.data.curves.new(name, "CURVE"); cu.dimensions = "3D"; cu.bevel_depth = depth; cu.bevel_resolution = 4
    sp = cu.splines.new("BEZIER"); sp.bezier_points.add(len(pts) - 1)
    for bp_, p in zip(sp.bezier_points, pts):
        bp_.co = p; bp_.handle_left_type = bp_.handle_right_type = "AUTO"
    o = bpy.data.objects.new(name, cu); bpy.context.collection.objects.link(o); o.data.materials.append(M["mouth"]); return o

my = surface_y(0, 1.04) - 0.005
mouths = {
    "closed": [mouth_curve("m_closed", [(-0.13, my, 1.07), (0, my - 0.01, 1.0), (0.13, my, 1.07)])],
    "mid": [sphere("m_mid", (0, my + 0.03, 1.03), (0.1, 0.05, 0.055), "mouth"), sphere("t_mid", (0, my + 0.01, 1.005), (0.055, 0.03, 0.025), "tongue", 16)],
    "open": [sphere("m_open", (0, my + 0.03, 1.01), (0.12, 0.05, 0.1), "mouth"), sphere("t_open", (0, my + 0.0, 0.96), (0.065, 0.035, 0.035), "tongue", 16)],
    "oh": [sphere("m_oh", (0, my + 0.03, 1.0), (0.075, 0.05, 0.1), "mouth")],
}

# --- scarf: a ring round the neck and a tail
bpy.ops.mesh.primitive_torus_add(major_radius=0.86, minor_radius=0.16, major_segments=64, minor_segments=16, location=(0, 0, 0.62))
scarf = bpy.context.object; scarf.name = "scarf"; scarf.scale = (1.0, 0.88, 0.9); scarf.data.materials.append(M["scarf"]); smooth(scarf, 1)
bpy.ops.mesh.primitive_cube_add(location=(0.42, -0.8, 0.28))
tail = bpy.context.object; tail.name = "tail"; tail.scale = (0.16, 0.05, 0.36); tail.rotation_euler = (0.15, 0, -0.22)
tail.data.materials.append(M["scarf"]); bv = tail.modifiers.new("bevel", "BEVEL"); bv.width = 0.04; bv.segments = 3; smooth(tail, 2)

# --- arms on shoulder pivots, and feet
arms = {}
for side in (-1, 1):
    piv = bpy.data.objects.new(f"shoulder{side}", None); bpy.context.collection.objects.link(piv)
    piv.location = (0.84 * side, -0.28, 0.98)
    arm = sphere(f"arm{side}", (0.84 * side + 0.1 * side, -0.28, 0.64), (0.13, 0.13, 0.38), "body", 24, parent=piv)
    arms[side] = piv
for side in (-1, 1):
    sphere(f"foot{side}", (0.36 * side, -0.16, 0.07), (0.22, 0.3, 0.09), "foot", 24)

# --- shadow catcher, lights, camera
if os.environ.get("CHALK_FLOOR"):
    bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, 0)); fl = bpy.context.object; fl.is_shadow_catcher = True
def area(name, loc, energy, size, color=(1, 1, 1)):
    l = bpy.data.lights.new(name, "AREA"); l.energy = energy; l.size = size; l.color = color
    o = bpy.data.objects.new(name, l); bpy.context.collection.objects.link(o); o.location = loc
    d = Vector((0, 0, 1.1)) - o.location; o.rotation_euler = d.to_track_quat("-Z", "Y").to_euler(); return o
area("key", (-3.5, -4.5, 4.5), 900, 4)
area("fill", (4, -3.5, 2.0), 260, 5)
area("rim", (2.5, 4.0, 3.5), 700, 3, (1.0, 0.78, 0.45))
w = bpy.data.worlds.new("w"); w.use_nodes = True; w.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.35
w.node_tree.nodes["Background"].inputs["Color"].default_value = hexcol("#2a2e3a"); sc.world = w
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); bpy.context.collection.objects.link(cam); sc.camera = cam
cam.data.lens = 50

def look(angle_deg=0, dist=5.6, h=1.3, target=1.1):
    a = math.radians(angle_deg)
    cam.location = (math.sin(a) * dist, -math.cos(a) * dist, h)
    d = Vector((0, 0, target)) - cam.location; cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()

# --- poses
def reset():
    for ms in mouths.values():
        for o in ms: o.hide_render = True
    for side in (-1, 1):
        arms[side].rotation_euler = (0, -0.22 * side, 0)
        face[f"lid{side}"].hide_render = True; face[f"eye{side}"].hide_render = False; face[f"hl{side}"].hide_render = False
        face[f"eye{side}"].scale = (0.13, 0.06, 0.155); face[f"brow{side}"].location.z = 1.62; face[f"brow{side}"].rotation_euler = (0, 0, 0)
    body.rotation_euler = (0, 0, 0)

def show_mouth(k):
    for o in mouths[k]: o.hide_render = False

def blink():
    for side in (-1, 1):
        face[f"eye{side}"].hide_render = True; face[f"hl{side}"].hide_render = True; face[f"lid{side}"].hide_render = False

def pose(name):
    reset(); look(0)
    if name == "hello":
        show_mouth("open"); arms[1].rotation_euler = (-0.35, -2.5, 0)
    elif name == "talk":
        show_mouth("mid")
    elif name == "rest":
        show_mouth("closed")
    elif name == "blink":
        show_mouth("closed"); blink()
    elif name == "shocked":
        show_mouth("oh")
        for side in (-1, 1):
            face[f"eye{side}"].scale = (0.15, 0.06, 0.19); face[f"brow{side}"].location.z = 1.72
            arms[side].rotation_euler = (-0.3, -1.5 * side, 0)
    elif name == "point":  # points up and to the viewer's left, at a card
        show_mouth("mid"); arms[-1].rotation_euler = (-0.45, 2.15, 0)
        face["brow-1"].location.z = 1.66
    elif name == "think":
        show_mouth("closed"); arms[1].rotation_euler = (-1.9, -0.55, 0)
        face["brow1"].location.z = 1.68; face["brow-1"].rotation_euler = (0, -0.25, 0)
    elif name == "cheer":
        show_mouth("open")
        for side in (-1, 1): arms[side].rotation_euler = (-0.35, -2.45 * side, 0)
    elif name == "three_quarter":
        show_mouth("closed"); look(35)
    elif name == "side":
        show_mouth("closed"); look(90)
    else:
        raise SystemExit(f"unknown pose {name}")

import os
os.makedirs(OUT, exist_ok=True)
for p in POSES:
    # "point.open" = point's arms with the open mouth; "point.blink" = closed mouth, eyes shut
    base, _, extra = p.partition(".")
    pose(base)
    if extra:
        for ms in mouths.values():
            for o in ms: o.hide_render = True
        show_mouth("closed" if extra == "blink" else extra)
        if extra == "blink": blink()
    sc.render.filepath = os.path.join(OUT, f"{p}.png"); bpy.ops.render.render(write_still=True)
    print("rendered", p, flush=True)
