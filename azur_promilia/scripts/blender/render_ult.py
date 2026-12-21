"""用游戏大招镜头渲染角色动作。

blender -b --python render_ult.py -- <fbx> <camera.json> <贴图目录> <动作名> <输出目录> [宽 高] [每 N 帧取一帧]
镜头 json 由 scripts/dump_camera.py 生成（Unity 原始坐标）。材质只用漫反射贴图做近似，
游戏的卡通着色、描边、特效不在其中。
"""
import bpy, sys, os, json, math
from mathutils import Matrix, Quaternion, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
fbx, cam_json, tex_dir, action_key, out_dir = argv[:5]
width, height = (int(argv[5]), int(argv[6])) if len(argv) > 6 else (1280, 720)
step = int(argv[7]) if len(argv) > 7 else 1

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=fbx, automatic_bone_orientation=True, ignore_leaf_bones=True, global_scale=100.0)
scene = bpy.context.scene
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
action = next(a for a in bpy.data.actions
              if a.name.startswith(arm.name + "|") and a.name.split("|")[1].endswith("@" + action_key))
arm.animation_data_create()
arm.animation_data.action = action
if hasattr(arm.animation_data, "action_slot") and action.slots:
    arm.animation_data.action_slot = action.slots[0]
anim_fps = scene.render.fps / scene.render.fps_base
print("SCENE_FPS", anim_fps, "ACTION", action.name, tuple(action.frame_range))

# 网格名 → 漫反射贴图关键字（与 MeshRecipe 中的部件对应）
TEXTURES = {"mesh_cloth": "tex_06_cloth_012_d", "mesh_clothtrans": "tex_06_clothtrans_012_d",
            "mesh_hair": "tex_06_hair_010_d", "mesh_hair01": "tex_06_hair01_010_d",
            "mesh_head": "tex_06_head_001_d_", "mesh_eye": "tex_06_eye_001_d"}
files = os.listdir(tex_dir)
for obj in (o for o in bpy.data.objects if o.type == "MESH"):
    key = next((v for k, v in TEXTURES.items() if obj.name == k), None)
    mat = bpy.data.materials.new(obj.name + "_mat")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = nodes.get("Principled BSDF")
    name = next((f for f in files if key and f.startswith(key)), None)
    if name:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(os.path.join(tex_dir, name))
        tex.image.alpha_mode = "NONE"
        mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        nodes.active = tex
        mat.diffuse_color = (1, 1, 1, 1)
    else:
        mat.diffuse_color = (0.12, 0.1, 0.12, 1)  # 眉毛等无贴图部件
    obj.data.materials.clear()
    obj.data.materials.append(mat)

scene.render.engine = "BLENDER_WORKBENCH"
shading = scene.display.shading
shading.light = "STUDIO"
shading.color_type = "TEXTURE"
shading.show_cavity = False
shading.show_object_outline = False
shading.show_specular_highlight = False
scene.render.resolution_x, scene.render.resolution_y = width, height
scene.world = bpy.data.worlds.new("w")
scene.world.color = (0.06, 0.08, 0.12)
scene.display_settings.display_device = "sRGB"
scene.view_settings.view_transform = "Standard"

# Unity(左手, Y 上) → AssetStudio FBX(X 取反) → Blender(Z 上)：(x, y, z) → (-x, -z, y)
AXES = Matrix(((-1, 0, 0), (0, 0, -1), (0, 1, 0)))
# Blender 相机看向本地 -Z，Unity 相机看向本地 +Z
CAM_FLIP = Matrix(((1, 0, 0), (0, 1, 0), (0, 0, -1)))

cam_data = bpy.data.cameras.new("ult_cam")
cam_data.sensor_fit = "VERTICAL"
cam_data.clip_start, cam_data.clip_end = 0.05, 500
cam = bpy.data.objects.new("ult_cam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam

with open(cam_json, encoding="utf-8") as f:
    track = json.load(f)
cam_fps = track["fps"]
out_dir = os.path.abspath(out_dir)
os.makedirs(out_dir, exist_ok=True)
start = int(action.frame_range[0])
for i in range(0, len(track["frames"]), step):
    k = track["frames"][i]
    rot = Quaternion((k["qw"], k["qx"], k["qy"], k["qz"])).to_matrix()
    world = AXES @ rot @ CAM_FLIP
    cam.matrix_world = Matrix.Translation(AXES @ Vector((k["px"], k["py"], k["pz"]))) @ world.to_4x4()
    cam_data.angle = math.radians(k["fov"])
    scene.frame_set(start + round(i / cam_fps * anim_fps))
    scene.render.filepath = os.path.join(out_dir, f"{i:04d}.png")
    bpy.ops.render.render(write_still=True)
print("DONE", len(track["frames"]))
