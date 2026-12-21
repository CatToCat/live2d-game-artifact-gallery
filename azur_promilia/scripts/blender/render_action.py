import bpy, sys, os, math
from mathutils import Vector
argv = sys.argv[sys.argv.index("--") + 1:]
fbx, out_dir, action_key = argv[0], argv[1], argv[2]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=fbx, automatic_bone_orientation=True, ignore_leaf_bones=True, global_scale=100.0)
scene = bpy.context.scene
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
# AssetStudio 导出的多骨架根 FBX 会把同一 clip 拆成多个 action（armature 一份、子根各一份）；取 armature 那份
action = next(a for a in bpy.data.actions
              if a.name.startswith(arm.name + "|") and a.name.split("|")[1].endswith("@" + action_key))
arm.animation_data_create()
arm.animation_data.action = action
if hasattr(arm.animation_data, "action_slot") and action.slots:
    arm.animation_data.action_slot = action.slots[0]
start, end = int(action.frame_range[0]), int(action.frame_range[1])
scene.frame_start, scene.frame_end = start, end

meshes = [o for o in bpy.data.objects if o.type == "MESH"]
for m in meshes:
    mat = bpy.data.materials.new("preview")
    mat.diffuse_color = (0.85, 0.82, 0.9, 1)
    m.data.materials.clear(); m.data.materials.append(mat)

def bounds():
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for m in meshes:
        ev = m.evaluated_get(dg)
        pts += [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx

cam_data = bpy.data.cameras.new("cam"); cam_data.type = "ORTHO"
cam = bpy.data.objects.new("cam", cam_data); scene.collection.objects.link(cam); scene.camera = cam
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN")); scene.collection.objects.link(sun)
sun.rotation_euler = (math.radians(50), 0, math.radians(30))
scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "STUDIO"; scene.display.shading.color_type = "MATERIAL"
scene.render.resolution_x, scene.render.resolution_y = 360, 480
scene.render.film_transparent = False
scene.world = bpy.data.worlds.new("w"); scene.world.color = (0.05, 0.07, 0.09)

out_dir = os.path.abspath(out_dir); os.makedirs(out_dir, exist_ok=True)
frames = [start + round((end - start) * i / 7) for i in range(8)]
for i, f in enumerate(frames):
    scene.frame_set(f)
    mn, mx = bounds()
    center = (mn + mx) / 2
    size = max(mx.x - mn.x, mx.y - mn.y, mx.z - mn.z, 0.05)
    cam_data.ortho_scale = size * 1.25
    cam.location = center + Vector((0, -10, 0))
    cam.rotation_euler = (math.radians(90), 0, 0)
    scene.render.filepath = os.path.join(out_dir, f"f{i}.png")
    bpy.ops.render.render(write_still=True)
    print("FRAME", f, tuple(round(v, 2) for v in center), round(size, 2))
