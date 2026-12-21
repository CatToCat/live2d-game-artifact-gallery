import bpy, sys, json
argv = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
for path in argv:
    bpy.ops.import_scene.fbx(filepath=path, automatic_bone_orientation=True)
info = {"objects": [], "actions": []}
for o in bpy.data.objects:
    entry = {"name": o.name, "type": o.type}
    if o.type == "ARMATURE":
        entry["bones"] = len(o.data.bones)
    if o.type == "MESH":
        entry["verts"] = len(o.data.vertices)
        entry["groups"] = len(o.vertex_groups)
    info["objects"].append(entry)
for a in bpy.data.actions:
    info["actions"].append({"name": a.name, "frames": list(a.frame_range), "fcurves": len(a.fcurves) if hasattr(a, "fcurves") else None})
print("INFO_JSON", json.dumps(info, ensure_ascii=False))
