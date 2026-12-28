"""Export rotatable handbook models from Azur Promilia Unity bundles.

The exporter follows the avatar-part names listed by each character's preview
prefab, uses the matching high-detail ``*_extra.fbx`` meshes, and writes static
bind-pose geometry to a self-contained glTF binary. It never modifies game
files. All 24 handbook characters are included, plus the four known costume prefabs
(101010 -> 101029, 104001/107003/109002 -> p1). A costume whose source bundle is
not installed locally is skipped with a warning, and the viewer falls back to
its 2D material (for example 109002 p1 needs incremental cloth textures that
are absent from the current install).

Example:
    AZUR_PROMILIA_GAME="Y:/4.Game/AzurPromilia/AzurPromilia_Game" \
      python azur_promilia/scripts/extract_handbook_models.py

Use ``--ids 104001`` to refresh a single character (and its costume) while
keeping the manifest limited to the refreshed models. Use ``--pose`` to export
the verified in-game character-page poses (``default_ui.glb``, with the held
weapon when configured) alongside the bind-pose models in the manifest.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import re
import struct
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import UnityPy
from UnityPy.helpers.MeshHelper import MeshHandler

import config as C
from bake_mtoon_models import convert_glb_file
from extract_assets import configure, split_parts
from ui_pose import load_pose_clip, load_ui_pose, transform_rigid


HERO_UNITS = {
    "101003": "1_04_101003",
    "101007": "1_01_101007",
    "101008": "1_01_101008",
    "101010": "1_07_101010",
    "101014": "1_04_101014",
    "102001": "1_04_102001",
    "103002": "1_07_103002",
    "104001": "1_06_104001",
    "107001": "1_04_107001",
    "107002": "1_05_107002",
    "107003": "1_02_107003",
    "108001": "1_04_108001",
    "108002": "1_03_108002",
    "108003": "1_03_108003",
    "108005": "1_04_108005",
    "109001": "1_04_109001",
    "109002": "1_04_109002",
    "111001": "1_05_111001",
    "112001": "1_07_112001",
    "112002": "1_05_112002",
    "199001": "1_06_199001",
    "199002": "1_15_199002",
    "199003": "1_01_199003",
    "199008": "1_04_199008",
}

# 换装 3D 预览 prefab：suffix -> 预览 prefab 的部件前缀（与前端 COSTUME_DEFS 对应）。
COSTUME_UNITS = {
    "101010": {"101029": "1_07_101029"},
    "104001": {"p1": "1_06_104001_p1"},
    "107003": {"p1": "1_02_107003_p1"},
    "109002": {"p1": "1_04_109002_p1"},
}

# 角色详情页（游戏内“角色”页）默认姿势——均与实机截图逐项核对过：
# - 109002 夏儿：装备初始长枪，播放装扮待机 UIclothing_show_weapon_idle（img2 装扮页与
#   img3 角色页一致）。武器的 anim_weapon_battle_10900201@UIclothing_show_weapon_idle
#   只动画化自身 Global/飘带节点，这里把 Global 叠加到角色 RightHandWeapon 骨骼上；
#   yaw 0.0 是正面视角。
# - 112001 姬瑟贝露：播放 UIDetail（叠手站姿，img4）；UIDetail 把角色整体转了约 90°，
#   正面视角 yaw≈1.67。
# yaw 为查看器相机绕 Y 轴的弧度（three.js 坐标，模型已做 X 镜像）。
# 其余角色在 bundle 索引里也有 anim_<id>@UIDetail.anim，但正面朝向/骨架/部件 clip
# 尚未逐个核对，暂不回退为游戏姿势（前端显示 2D）。
UI_POSE_CONFIGS: dict[str, dict[str, Any]] = {
    "109002": {
        "clip": "UIclothing_show_weapon_idle",
        "yaw": 0.0,
        "weapon": {
            "id": "weapon_battle_10900201",
            "bone": "Global/Hips/LowerBack/Spine/Spine1/RightShoulder/RightArm/RightForeArm/RightHand/RightHandWeapon",
            "mesh": "Assets/Arts/Character/Weapon/Battle/10900201/Model/fbx_weapon_battle_10900201_lod0.fbx",
            "meshName": "mesh_weapon_battle_10900201_lod0",
            "material": "Assets/Arts/Character/Weapon/Battle/10900201/Material/mat_weapon_battle_10900201_lod0.mat",
            "materialName": "mat_weapon_battle_10900201_lod0",
            "clip": "Assets/Arts/Character/Weapon/Battle/10900201/Animation/anim_weapon_battle_10900201@UIclothing_show_weapon_idle.anim",
            "root": "Global",
        },
    },
    "112001": {
        "clip": "UIDetail",
        "yaw": 1.67,
    },
}

# Exact diffuse maps used by the verified 104001 default recipe. Other part
# materials are discovered from their Material names and the bundle index.
SAMPLE_TEXTURE_FALLBACKS = {
    "mesh_head": "tex_06_head_001_d__y0a3.tga",
    "mesh_eye": "tex_06_eye_001_d__y0.tga",
    "mesh_eyebrow": "tex_06_head_001_d__y0a3.tga",
    "mesh_hair": "tex_06_hair_000_d__r0y0a3.tga",
    "mesh_hair01": "tex_06_hair01_000_d__r0y0a3.tga",
    "mesh_cloth": "tex_06_cloth_001_d__y0a3.tga",
    "mesh_cloth01": "tex_06_cloth01_001_d__y0a3.tga",
}

# 部分部件的贴图复用其他部件或命名规则不同。以下覆盖项均以材质的
# _DiffuseMap（或同包 Texture2D）的 (CAB, pathID) 核对过目标贴图。
MATERIAL_TEXTURE_ALIASES = {
    "07_cloth01_006": "07_cloth_006",       # mat_07_cloth01_006_extra -> tex_07_cloth_006_d
    "07_cloth02_006": "07_clothtrans_006",  # mat_07_cloth02_006_extra -> tex_07_clothtrans_006_d
    "07_clothtrans01_018": "07_clothtrans_018",
    "02_clothtrans01_004": "02_clothtrans_004",
    "02_clothtrans02_004": "02_clothtrans_004",
    "02_clothtrans03_004": "02_clothtrans_004",
    "02_clothtail_004": "02_clothtail_001",
    "04_head_031": "04_head_030",           # 031 头部复用 030 贴图
    "04_eyebrow_031": "04_head_030",
    "03_head_016": "03_head_017",           # 016 头部复用 017 贴图
    "03_eyebrow_016": "03_head_017",
    "06_ear_000": "15_ear_000",             # 06 耳朵与 15 共用
    "06_eyebrow_000": "06_head_003",        # 眉毛复用同包脸部贴图
    "15_eyebrow_000": "06_head_003",
}

TEXTURE_EXTENSIONS = {".tga", ".png", ".jpg", ".jpeg"}

# Unity 角色亚光/卡通着色器 → 查看器使用的材质类别。
TOON_SHADER_KINDS = {
    "Lens Render Pipeline/Character/Hair": "hair",
    "Lens Render Pipeline/Character/LOD/HairRamp": "hair",
    "Lens Render Pipeline/Character/NewHair": "hair",
    "Lens Render Pipeline/Character/Standard": "cloth",
    "Lens Render Pipeline/Character/Standard_Transparent": "cloth",
    "Lens Render Pipeline/Character/Standard_Room": "cloth",
    "Lens Render Pipeline/Character/Standard_Room_Transparent": "cloth",
    "Lens Render Pipeline/Character/LOD/Standard_Lite": "cloth",
    "Lens Render Pipeline/Character/LOD/Standard_Lite_Transparent": "cloth",
    "Lens Render Pipeline/Character/SimpleAlphaTest": "cloth",
    "Lens Render Pipeline/Character/Weapon": "cloth",
    "Lens Render Pipeline/Character/Weapon_Transparent": "cloth",
    "Lens Render Pipeline/Character/NewFace": "face",
    "Lens Render Pipeline/Character/Face": "face",
    "Lens Render Pipeline/Character/Eyes": "eyes",
    "Lens Render Pipeline/Character/Eyebrow": "eyebrow",
    "Lens Render Pipeline/Character/Expression": "eyebrow",
    "Lens Render Pipeline/Character/NewFur": "fur",
    "Lens Render Pipeline/Standard/Simple Lit": "simplelit",
}

# 从 Unity Material 的 m_SavedProperties 中提取给查看器着色用的参数子集。
TOON_COLOR_KEYS = (
    "_BaseColor", "_ColorMaxR", "_ColorMinR", "_PartColor", "_RampColor", "_RampPartColor",
    "_PaintHighlightDayColor", "_PaintHighlightNightColor", "_HairOutlineColor", "_SkinColor",
    "_SiwaColor", "_SpecColor", "_SpecularColor", "_DyeingColor", "_ColorAdjust", "_EdgeColor",
    "_ColorMin", "_ColorMax", "_HighLightColor1", "_color", "_DarkColor", "_DayColor",
    "_OutlineColor", "_RimLightColor",
)
TOON_FLOAT_KEYS = (
    "_DiffuseLayer1", "_UseRampPartColor", "_ColorSaturation", "_Matcap", "_AddMatcapIntensity",
    "_Specular", "_LayerSiwa", "_StockingValue", "_DenierMul", "_DenierPow", "_StockingWidth",
    "_StockingDepth", "_StockingBottomWdith", "_StockingThighFalloffPow", "_AlphaClip", "_Cutoff",
    "_Cull", "_UseSmoothNormal", "_UseDiffuse", "_Outline", "_Blend", "_Surface", "_Transparency",
    "_MakeupOn", "_SiwaBlackWhiteExchange", "_SwitchToMultiply", "_SilkDenier",
)

_common_texture_cache: dict[str, Any] = {}
_shader_name_cache: dict[str, Any] = {}


def read_index(path: Path) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    records: list[dict[str, Any]] = []
    by_path: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            if "container" not in record or "error" in record:
                continue
            records.append(record)
            for asset_path in record["container"]:
                by_path[asset_path.lower()].append(record)
    return records, by_path


def preferred_record(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not records:
        return None
    return max(records, key=lambda r: (r.get("scope") == "incr", r.get("mtime", 0)))


def find_asset_record(by_path: dict[str, list[dict[str, Any]]], asset_path: str) -> dict[str, Any] | None:
    return preferred_record(by_path.get(asset_path.lower(), []))


def find_model_record(
    by_path: dict[str, list[dict[str, Any]]],
    part_name: str,
) -> tuple[str, dict[str, Any]] | None:
    match = re.fullmatch(r"\d+_(\d+)_(.+)", part_name)
    if not match:
        return None
    version, suffix = match.groups()
    for quality in ("extra", "lod0"):
        stem = f"fbx_{version}_{suffix}_{quality}.fbx"
        candidates = []
        for lower_path, records in by_path.items():
            if not lower_path.endswith("/" + stem.lower()):
                continue
            record = preferred_record(records)
            if not record:
                continue
            original = next((p for p in record.get("container", []) if p.lower() == lower_path), lower_path)
            candidates.append((original, record))
        if candidates:
            candidates.sort(key=lambda pair: (pair[1].get("scope") == "incr", pair[1].get("mtime", 0)), reverse=True)
            return candidates[0]
    return None


def bundle_environment(game: Path, record: dict[str, Any], cache: dict[tuple[str, str], UnityPy.Environment]) -> UnityPy.Environment:
    key = (record["scope"], record["bundle"])
    if key in cache:
        return cache[key]
    path = C.bundle_dirs(game, record["package"])[record["scope"]] / record["bundle"]
    if not path.is_file():
        raise FileNotFoundError(f"Bundle not found: {path}")
    env = UnityPy.Environment()
    for index, part in enumerate(split_parts(path.read_bytes())):
        env.load_file(part, name=f"{path.name}#{index}")
    cache[key] = env
    return env


def get_prefab_parts(
    game: Path,
    hero_id: str,
    by_path: dict[str, list[dict[str, Any]]],
    cache: dict[tuple[str, str], UnityPy.Environment],
    unit: str | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    unit = unit or HERO_UNITS[hero_id]
    prefab_path = f"Assets/Program/Avatar/PV/Prefab/pre_{unit}.prefab"
    record = find_asset_record(by_path, prefab_path)
    if not record:
        raise ValueError(f"Preview prefab missing from bundle index: {prefab_path}")
    env = bundle_environment(game, record, cache)
    ptr = env.container.container_dict.get(prefab_path)
    if not ptr:
        raise ValueError(f"Preview prefab container missing: {prefab_path}")
    prefab_file = ptr.deref().assets_file
    for obj in prefab_file.objects.values():
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        data = tree.get("data")
        part_map = data.get("part", {}).get("avatarPartMap", {}) if isinstance(data, dict) else {}
        entries = part_map.get("m_entries", []) if isinstance(part_map, dict) else []
        if entries:
            return unit, [entry for entry in entries if entry.get("partName") and entry.get("renderers")]
    raise ValueError(f"No avatarPartMap found in preview prefab: {prefab_path}")


def png_bytes_from_image(image: Any) -> bytes | None:
    if image is None:
        return None
    try:
        output = io.BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
    except Exception:
        return None


def original_path_for_lower(by_path: dict[str, list[dict[str, Any]]], lower_path: str) -> str:
    for record in by_path.get(lower_path, []):
        for original in record.get("container", []):
            if original.lower() == lower_path:
                return original
    return lower_path


def load_texture_object(
    game: Path,
    asset_path: str,
    by_path: dict[str, list[dict[str, Any]]],
    cache: dict[tuple[str, str], UnityPy.Environment],
) -> Any | None:
    record = find_asset_record(by_path, asset_path)
    if not record:
        return None
    try:
        env = bundle_environment(game, record, cache)
    except Exception:
        return None
    ptr = env.container.container_dict.get(asset_path)
    if not ptr:
        lowered = asset_path.lower()
        ptr = next((value for key, value in env.container.container_dict.items() if key.lower() == lowered), None)
    if not ptr:
        return None
    try:
        return ptr.deref()
    except Exception:
        return None


def image_bytes_for_texture(
    game: Path,
    asset_path: str,
    by_path: dict[str, list[dict[str, Any]]],
    cache: dict[tuple[str, str], UnityPy.Environment],
) -> bytes | None:
    obj = load_texture_object(game, asset_path, by_path, cache)
    if obj is None:
        return None
    try:
        return png_bytes_from_image(obj.read().image)
    except Exception:
        return None


def texture_candidate_paths_for_material(
    material_name: str,
    mesh_name: str,
    by_path: dict[str, list[dict[str, Any]]],
    fallback_paths: dict[str, str],
) -> list[str]:
    material_stem = re.sub(r"_(?:extra|extramobile|lod\d+)$", "", material_name, flags=re.I)
    part_stem = material_stem.removeprefix("mat_")
    texture_stems: list[str] = []
    alias = MATERIAL_TEXTURE_ALIASES.get(part_stem)
    if alias:
        texture_stems.append("tex_" + alias)
    texture_stems.append("tex_" + part_stem)
    # 眉毛 / 睫毛 / 嘴部没有独立贴图时，游戏共用头部贴图。
    for token in ("eyebrow", "eyelash", "mouth"):
        if token in part_stem.lower():
            texture_stems.append("tex_" + re.sub(token, "head", part_stem, flags=re.I))
    result: list[str] = []
    for texture_stem in dict.fromkeys(texture_stems):
        candidates: list[str] = []
        for lower_path in by_path:
            if "/texture/" not in lower_path:
                continue
            name = lower_path.rsplit("/", 1)[-1]
            if name.startswith(texture_stem.lower()) and Path(name).suffix.lower() in TEXTURE_EXTENSIONS:
                candidates.append(lower_path)
        diffuse = [p for p in candidates if re.search(r"_(?:d|dy|diffuse)(?:_|\.)", p.rsplit("/", 1)[-1])]
        ordered = sorted(diffuse) + [p for p in sorted(candidates) if p not in diffuse]
        for lower_path in ordered:
            original = original_path_for_lower(by_path, lower_path)
            if original not in result:
                result.append(original)
    fallback = fallback_paths.get(mesh_name)
    if fallback:
        for lower_path in by_path:
            if lower_path.rsplit("/", 1)[-1] == fallback.lower():
                original = original_path_for_lower(by_path, lower_path)
                if original not in result:
                    result.append(original)
    return result


def texture_path_for_material(
    material_name: str,
    mesh_name: str,
    by_path: dict[str, list[dict[str, Any]]],
    fallback_paths: dict[str, str],
) -> str | None:
    candidates = texture_candidate_paths_for_material(material_name, mesh_name, by_path, fallback_paths)
    return candidates[0] if candidates else None


def pptr_target(pptr: Any, assets_file: Any) -> tuple[str, int] | None:
    if not isinstance(pptr, dict) or not pptr.get("m_PathID"):
        return None
    file_id = int(pptr.get("m_FileID") or 0)
    if file_id > 0 and 0 < file_id <= len(assets_file.externals):
        cab = assets_file.externals[file_id - 1].path.rsplit("/", 1)[-1]
    else:
        cab = assets_file.name
    return cab, int(pptr["m_PathID"])


def texture_matches_pptr(texture_obj: Any, target: tuple[str, int] | None) -> bool:
    if target is None:
        return True
    return texture_obj.assets_file.name == target[0] and texture_obj.path_id == target[1]


def resolve_material_texture(
    game: Path,
    pptr: Any,
    material_object: Any,
    candidates: list[str],
    by_path: dict[str, list[dict[str, Any]]],
    cache: dict[tuple[str, str], UnityPy.Environment],
) -> tuple[str | None, Any | None, bool]:
    """按材质 PPtr 校验候选贴图；校验失败时退回首个可读候选。"""
    material_af = material_object.assets_file
    target = pptr_target(pptr, material_af)
    first: tuple[str, Any] | None = None
    for path in candidates:
        obj = load_texture_object(game, path, by_path, cache)
        if obj is None:
            continue
        if first is None:
            first = (path, obj)
        if texture_matches_pptr(obj, target):
            return path, obj, True
    if first is not None:
        return first[0], first[1], False
    # 同文件内引用（m_FileID=0）可直接按 PathID 取。
    if target is not None and target[0] == material_af.name:
        obj = material_af.objects.get(target[1])
        if obj is not None:
            return None, obj, True
    return None, None, False


def ilm_candidate_paths(
    diffuse_path: str | None,
    material_name: str,
    by_path: dict[str, list[dict[str, Any]]],
) -> list[str]:
    """Find likely ILM paths by name; the material PPtr is used to validate them."""
    candidates: list[str] = []
    if diffuse_path:
        filename = diffuse_path.rsplit("/", 1)[-1]
        replaced = re.sub(r"_d(?=_|\.)", "_ilm", filename, flags=re.I)
        if replaced != filename:
            parent = diffuse_path.rsplit("/", 1)[0]
            candidates.append(f"{parent}/{replaced}")
    stem = re.sub(r"_(?:extra|extramobile|lod\d+)$", "", material_name, flags=re.I)
    texture_stem = "tex_" + stem.removeprefix("mat_") + "_ilm"
    for lower_path in by_path:
        if "/texture/" not in lower_path:
            continue
        filename = lower_path.rsplit("/", 1)[-1]
        if filename.startswith(texture_stem.lower()) and Path(filename).suffix.lower() in TEXTURE_EXTENSIONS:
            original = original_path_for_lower(by_path, lower_path)
            if original not in candidates:
                candidates.append(original)
    return candidates


def common_texture_index(
    game: Path,
    by_path: dict[str, list[dict[str, Any]]],
    cache: dict[tuple[str, str], UnityPy.Environment],
) -> dict[tuple[str, int], dict[str, Any]]:
    """索引公共 Ramp / Matcap 贴图：(CAB, pathID) → PNG。"""
    if "index" in _common_texture_cache:
        return _common_texture_cache["index"]
    index: dict[tuple[str, int], dict[str, Any]] = {}
    wanted = ("/character/common/texture/ramp/", "/character/common/texture/matcap/")
    seen_bundles: set[tuple[str, str]] = set()
    for lower_path, records in by_path.items():
        if not any(part in lower_path for part in wanted):
            continue
        for record in records:
            key = (record["scope"], record["bundle"])
            if key in seen_bundles:
                continue
            seen_bundles.add(key)
            try:
                env = bundle_environment(game, record, cache)
            except Exception:
                continue
            for obj in env.objects:
                if obj.type.name != "Texture2D":
                    continue
                try:
                    texture = obj.read()
                    png = png_bytes_from_image(texture.image)
                except Exception:
                    continue
                if png:
                    index[(obj.assets_file.name, obj.path_id)] = {
                        "name": texture.m_Name,
                        "png": png,
                        "width": int(getattr(texture, "m_Width", 0) or 0),
                        "height": int(getattr(texture, "m_Height", 0) or 0),
                    }
    _common_texture_cache["index"] = index
    return index


def shader_name_map(
    game: Path,
    by_path: dict[str, list[dict[str, Any]]],
    cache: dict[tuple[str, str], UnityPy.Environment],
) -> dict[int, str]:
    if "names" in _shader_name_cache:
        return _shader_name_cache["names"]
    names: dict[int, str] = {}
    record = find_asset_record(by_path, "Packages/com.unity.render-pipelines.azur/Shaders/Character/Toon_Standard.shader")
    if record:
        try:
            env = bundle_environment(game, record, cache)
            for obj in env.objects:
                if obj.type.name != "Shader":
                    continue
                try:
                    tree = obj.read_typetree()
                    name = tree.get("m_ParsedForm", {}).get("m_Name") or tree.get("m_Name")
                except Exception:
                    continue
                if name:
                    names[obj.path_id] = name
        except Exception:
            pass
    _shader_name_cache["names"] = names
    return names


def downsample_png(png: bytes, max_size: int = 512) -> bytes:
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(png)).convert("RGB")
        if max(image.size) > max_size:
            image.thumbnail((max_size, max_size), Image.LANCZOS)
        output = io.BytesIO()
        image.save(output, format="PNG", optimize=True)
        return output.getvalue()
    except Exception:
        return png


def downsample_rgba_png(png: bytes, max_size: int = 512) -> bytes:
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(png)).convert("RGBA")
        if max(image.size) > max_size:
            image.thumbnail((max_size, max_size), Image.LANCZOS)
        output = io.BytesIO()
        image.save(output, format="PNG", optimize=True)
        return output.getvalue()
    except Exception:
        return png


def denier_candidate_paths(diffuse_path: str | None, material_name: str, by_path: dict[str, list[dict[str, Any]]]) -> list[str]:
    candidates: list[str] = []
    if diffuse_path:
        replaced = re.sub(r"_d1(__)", r"_denier1\1", diffuse_path, flags=re.I)
        if replaced != diffuse_path:
            candidates.append(replaced)
        replaced = re.sub(r"_d(__)", r"_denier\1", diffuse_path, flags=re.I)
        if replaced != diffuse_path and replaced not in candidates:
            candidates.append(replaced)
    material_stem = re.sub(r"_(?:extra|extramobile|lod\d+)$", "", material_name, flags=re.I)
    part_stem = material_stem.removeprefix("mat_").removesuffix("_extra")
    for stem in (part_stem, re.sub(r"_\d+$", "", part_stem)):
        for suffix in ("_denier", "_denier1"):
            for lower_path in by_path:
                if "/texture/" not in lower_path:
                    continue
                name = lower_path.rsplit("/", 1)[-1]
                if name.startswith(f"tex_{stem}{suffix}".lower()) and Path(name).suffix.lower() in TEXTURE_EXTENSIONS:
                    original = original_path_for_lower(by_path, lower_path)
                    if original not in candidates:
                        candidates.append(original)
    return candidates


def build_toon_extras(
    game: Path,
    material_tree: dict[str, Any],
    material_object: Any,
    shader_name: str,
    texture_object: Any,
    diffuse_path: str | None,
    by_path: dict[str, list[dict[str, Any]]],
    cache: dict[tuple[str, str], UnityPy.Environment],
    *,
    add_texture: Any,
) -> dict[str, Any] | None:
    """构建 glTF material.extras.toon，内嵌 Ramp/Matcap/ILM/Denier 贴图索引。"""
    kind = TOON_SHADER_KINDS.get(shader_name)
    if not kind:
        return None
    saved = material_tree.get("m_SavedProperties", {})
    colors = {name: value for name, value in saved.get("m_Colors", []) if name in TOON_COLOR_KEYS}
    floats = {name: value for name, value in saved.get("m_Floats", []) if name in TOON_FLOAT_KEYS}
    tex_envs = dict(saved.get("m_TexEnvs", []))
    material_af = material_object.assets_file
    common_index = common_texture_index(game, by_path, cache)

    def embed_common(env_name: str, label: str) -> int | None:
        entry_pptr = tex_envs.get(env_name, {}).get("m_Texture")
        target = pptr_target(entry_pptr, material_af)
        if target is None:
            return None
        entry = common_index.get(target)
        if not entry:
            return None
        return add_texture(entry["png"], f"{label}_{entry['name']}")

    extras: dict[str, Any] = {
        "kind": kind,
        "shader": shader_name.rsplit("/", 1)[-1],
        "keywords": list(material_tree.get("m_ValidKeywords") or []),
        "colors": {name: [float(c.get(axis, 0.0)) for axis in ("r", "g", "b", "a")] for name, c in colors.items()},
        "floats": {name: float(value) for name, value in floats.items()},
        "hasDiffuseMap": texture_object is not None,
    }
    ramp_index = None
    if kind in ("hair", "cloth", "face", "fur"):
        ramp_index = embed_common("_ColorRamp", "ramp")
        if ramp_index is not None:
            extras["rampTexture"] = ramp_index
    matcap_index = None
    if kind == "hair":
        matcap_index = embed_common("_Matcap", "matcap")
        if matcap_index is not None:
            extras["matcapTexture"] = matcap_index

    keywords = set(extras["keywords"])
    if kind == "cloth":
        # ILM 贴图：G 通道是固有阴影/AO，供查看器增强服装明暗层次。
        ilm_pptr = tex_envs.get("_ILMMap", {}).get("m_Texture")
        if ilm_pptr and (ilm_pptr.get("m_PathID") or ilm_pptr.get("m_FileID")):
            ilm_candidates = ilm_candidate_paths(diffuse_path, material_tree.get("m_Name", ""), by_path)
            _, ilm_obj, _ = resolve_material_texture(
                game, ilm_pptr, material_object, ilm_candidates, by_path, cache
            )
            if ilm_obj is not None:
                try:
                    png = png_bytes_from_image(ilm_obj.read().image)
                except Exception:
                    png = None
                if png:
                    ilm_texture = ilm_obj.read()
                    ilm_key = f"{ilm_obj.assets_file.name}_{ilm_obj.path_id}"
                    extras["ilmTexture"] = add_texture(
                        downsample_rgba_png(png, 1024), f"ilm_{ilm_key}_{ilm_texture.m_Name}"
                    )
    if kind == "cloth" and "_SIWA_ON" in keywords and floats.get("_LayerSiwa", 1.0) > 0.5:
        denier_pptr = tex_envs.get("_DenierMap", {}).get("m_Texture")
        target = pptr_target(denier_pptr, material_af)
        if target is not None:
            candidates = denier_candidate_paths(diffuse_path, material_tree.get("m_Name", ""), by_path)
            for path in candidates:
                obj = load_texture_object(game, path, by_path, cache)
                if obj is None or not texture_matches_pptr(obj, target):
                    continue
                try:
                    texture = obj.read()
                    png = png_bytes_from_image(texture.image)
                except Exception:
                    png = None
                if not png:
                    continue
                thumb = downsample_png(png, 512)
                extras["siwaTexture"] = add_texture(thumb, f"denier_{texture.m_Name}")
                break
    return extras


class GLBBuilder:
    """Minimal GLB 2 writer for static, textured triangle meshes."""

    def __init__(self) -> None:
        self.binary = bytearray()
        self.views: list[dict[str, Any]] = []
        self.accessors: list[dict[str, Any]] = []
        self.images: list[dict[str, Any]] = []
        self.textures: list[dict[str, Any]] = []
        self.materials: list[dict[str, Any]] = []
        self.meshes: list[dict[str, Any]] = []
        self.nodes: list[dict[str, Any]] = [{"name": "Azur Promilia character", "children": []}]
        self.texture_cache: dict[str, int] = {}

    def add_bytes(self, data: bytes, target: int | None = None) -> int:
        while len(self.binary) % 4:
            self.binary.append(0)
        offset = len(self.binary)
        self.binary.extend(data)
        view: dict[str, Any] = {"buffer": 0, "byteOffset": offset, "byteLength": len(data)}
        if target:
            view["target"] = target
        self.views.append(view)
        return len(self.views) - 1

    def add_accessor(
        self,
        values: Any,
        *,
        component_type: int,
        accessor_type: str,
        target: int | None = None,
        minimum: list[float] | None = None,
        maximum: list[float] | None = None,
    ) -> int:
        view = self.add_bytes(values.tobytes(), target)
        count = len(values)
        accessor: dict[str, Any] = {"bufferView": view, "componentType": component_type, "count": count, "type": accessor_type}
        if minimum is not None:
            accessor["min"] = minimum
        if maximum is not None:
            accessor["max"] = maximum
        self.accessors.append(accessor)
        return len(self.accessors) - 1

    def add_texture(self, image_data: bytes, name: str) -> int:
        image_view = self.add_bytes(image_data)
        self.images.append({"name": name, "bufferView": image_view, "mimeType": "image/png"})
        self.textures.append({"sampler": 0, "source": len(self.images) - 1})
        return len(self.textures) - 1

    def add_shared_texture(self, key: str, image_data: bytes, name: str) -> int:
        if key not in self.texture_cache:
            self.texture_cache[key] = self.add_texture(image_data, name)
        return self.texture_cache[key]

    def add_material(
        self,
        name: str,
        texture: int | None,
        *,
        extras: dict[str, Any] | None = None,
        alpha_mode: str | None = None,
        alpha_cutoff: float | None = None,
    ) -> int:
        pbr: dict[str, Any] = {"baseColorFactor": [1, 1, 1, 1], "metallicFactor": 0.0, "roughnessFactor": 0.82}
        if texture is not None:
            pbr["baseColorTexture"] = {"index": texture}
        material: dict[str, Any] = {"name": name, "pbrMetallicRoughness": pbr, "doubleSided": True}
        if alpha_mode:
            material["alphaMode"] = alpha_mode
        if alpha_cutoff is not None:
            material["alphaCutoff"] = alpha_cutoff
        if extras:
            material["extras"] = extras
        self.materials.append(material)
        return len(self.materials) - 1

    def add_primitive(self, name: str, vertices: Any, normals: Any, uvs: Any, indices: Any, material: int) -> None:
        import numpy as np

        pos = np.asarray(vertices, dtype="<f4")
        norm = np.asarray(normals, dtype="<f4")
        uv = np.asarray(uvs, dtype="<f4")
        idx = np.asarray(indices, dtype="<u4" if len(pos) > 65535 else "<u2")
        attributes = {
            "POSITION": self.add_accessor(pos, component_type=5126, accessor_type="VEC3", target=34962,
                                           minimum=pos.min(axis=0).astype(float).tolist(), maximum=pos.max(axis=0).astype(float).tolist()),
            "NORMAL": self.add_accessor(norm, component_type=5126, accessor_type="VEC3", target=34962),
            "TEXCOORD_0": self.add_accessor(uv, component_type=5126, accessor_type="VEC2", target=34962),
        }
        index_accessor = self.add_accessor(idx, component_type=5125 if idx.dtype.itemsize == 4 else 5123,
                                           accessor_type="SCALAR", target=34963,
                                           minimum=[int(idx.min())], maximum=[int(idx.max())])
        self.meshes.append({"name": name, "primitives": [{"attributes": attributes, "indices": index_accessor, "material": material, "mode": 4}]})
        self.nodes[0]["children"].append(len(self.nodes))
        self.nodes.append({"name": name, "mesh": len(self.meshes) - 1})

    def save(self, path: Path) -> None:
        while len(self.binary) % 4:
            self.binary.append(0)
        document = {
            "asset": {"version": "2.0", "generator": "Azur Promilia handbook sample exporter"},
            "scene": 0,
            "scenes": [{"nodes": [0]}],
            "nodes": self.nodes,
            "meshes": self.meshes,
            "materials": self.materials,
            "textures": self.textures,
            "images": self.images,
            "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}],
            "accessors": self.accessors,
            "bufferViews": self.views,
            "buffers": [{"byteLength": len(self.binary)}],
        }
        json_bytes = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        json_bytes += b" " * ((-len(json_bytes)) % 4)
        binary = bytes(self.binary)
        total = 12 + 8 + len(json_bytes) + 8 + len(binary)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as output:
            output.write(struct.pack("<4sII", b"glTF", 2, total))
            output.write(struct.pack("<I4s", len(json_bytes), b"JSON"))
            output.write(json_bytes)
            output.write(struct.pack("<I4s", len(binary), b"BIN\x00"))
            output.write(binary)


def load_weapon_mesh(env: Any, mesh_name: str) -> Any:
    """Find one weapon Mesh by name inside a multi-part bundle environment."""
    for obj in env.objects:
        if obj.type.name != "Mesh":
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        if tree.get("m_Name") == mesh_name:
            return obj.read()
    raise ValueError(f"Weapon mesh not found in bundle: {mesh_name}")


def add_weapon_to_builder(
    builder: GLBBuilder,
    game: Path,
    by_path: dict[str, list[dict[str, Any]]],
    cache: dict[tuple[str, str], UnityPy.Environment],
    cfg: dict[str, Any],
    weapon_pose: Any,
    hand_matrix: Any,
    diffuse_cache: dict[str, bytes | None],
    missing_textures: list[str],
) -> None:
    """把武器网格按 ``RightHandWeapon`` 世界矩阵 × 武器 clip 根变换挂进同一 GLB。

    武器 prefab 只有单位阵的根节点与一个 SkinnedMeshRenderer（1 骨、bindpose 为单位阵），
    武器动画片段只动画化自身根节点 ``Global`` 与飘带子节点，因此游戏内效果等价于
    把武器顶点用 ``HandWorld @ GlobalClip`` 变换；必须在 convert_glb_file 之前写入原始 GLB。
    """
    import numpy as np

    clip_record = find_asset_record(by_path, cfg["clip"])
    if not clip_record:
        raise FileNotFoundError(cfg["clip"])
    mesh = load_weapon_mesh(bundle_environment(game, clip_record, cache), cfg["meshName"])
    handler = MeshHandler(mesh)
    handler.process()
    if not handler.m_Vertices:
        raise ValueError(f"Weapon mesh has no vertices: {cfg['meshName']}")
    positions = np.asarray(handler.m_Vertices, dtype=np.float64)
    normals = np.asarray(handler.m_Normals, dtype=np.float64) if handler.m_Normals else np.zeros_like(positions)
    root = weapon_pose.local_channel_matrix(cfg.get("root", "Global"))
    if root is None:
        root = np.eye(4, dtype=np.float64)
    posed_positions, posed_normals = transform_rigid(hand_matrix @ root, positions, normals)
    positions = posed_positions.astype(np.float32)
    normals = posed_normals.astype(np.float32)
    # 与角色网格一致：Unity 左手系 -> three.js 右手系，三角形绕序与 UV V 同步翻转。
    positions[:, 0] *= -1
    normals[:, 0] *= -1
    if handler.m_UV0:
        uvs = np.asarray(handler.m_UV0, dtype=np.float32)[:, :2].copy()
        uvs[:, 1] = 1.0 - uvs[:, 1]
    else:
        uvs = np.zeros((len(positions), 2), dtype=np.float32)
    triangles = [triangle for submesh in handler.get_triangles() for triangle in submesh]
    indices = np.asarray([index for tri in triangles for index in (tri[2], tri[1], tri[0])], dtype=np.uint32)
    if not len(indices):
        raise ValueError(f"Weapon mesh has no triangles: {cfg['meshName']}")

    material_path = cfg["material"]
    material_record = find_asset_record(by_path, material_path)
    if not material_record:
        raise FileNotFoundError(material_path)
    material_env = bundle_environment(game, material_record, cache)
    ptr = material_env.container.container_dict.get(material_path)
    if ptr is None:
        lowered = material_path.lower()
        ptr = next((value for key, value in material_env.container.container_dict.items() if key.lower() == lowered), None)
    if ptr is None:
        raise ValueError(f"Weapon material container missing: {material_path}")
    material_obj = ptr.deref()
    material_tree = material_obj.read_typetree()
    material_name = material_tree.get("m_Name") or cfg.get("materialName") or Path(material_path).stem
    shader_names = shader_name_map(game, by_path, cache)
    shader_name = shader_names.get(material_tree.get("m_Shader", {}).get("m_PathID"), "")

    tex_envs = dict(material_tree.get("m_SavedProperties", {}).get("m_TexEnvs", []))
    diffuse_pptr = tex_envs.get("_DiffuseMap", {}).get("m_Texture")
    candidates = texture_candidate_paths_for_material(material_name, cfg["meshName"], by_path, {})
    texture_path: str | None = None
    texture_obj = None
    if diffuse_pptr:
        texture_path, texture_obj, _ = resolve_material_texture(
            game, diffuse_pptr, material_obj, candidates, by_path, cache
        )
    if texture_obj is None and candidates:
        first = load_texture_object(game, candidates[0], by_path, cache)
        if first is not None:
            texture_path, texture_obj = candidates[0], first

    texture = None
    if texture_obj is not None:
        texture_key = f"{texture_obj.assets_file.name}:{texture_obj.path_id}"
        if texture_key not in diffuse_cache:
            try:
                diffuse_cache[texture_key] = png_bytes_from_image(texture_obj.read().image)
            except Exception:
                diffuse_cache[texture_key] = None
        texture_data = diffuse_cache[texture_key]
        if texture_data:
            if texture_key in builder.texture_cache:
                texture = builder.texture_cache[texture_key]
            else:
                texture = builder.add_texture(texture_data, Path(texture_path).stem if texture_path else cfg["meshName"])
                builder.texture_cache[texture_key] = texture
    if texture is None:
        missing_textures.append(material_name)

    extras = build_toon_extras(
        game, material_tree, material_obj, shader_name, texture_obj, texture_path,
        by_path, cache,
        add_texture=lambda png, name: builder.add_shared_texture(name, png, name),
    )
    keywords = set(material_tree.get("m_ValidKeywords") or [])
    floats = dict(material_tree.get("m_SavedProperties", {}).get("m_Floats", []))
    alpha_mode = None
    alpha_cutoff = None
    if "Transparent" in shader_name:
        alpha_mode = "BLEND"
    if "_ALPHATEST_ON" in keywords or "SimpleAlphaTest" in shader_name:
        alpha_mode = "MASK"
        alpha_cutoff = float(floats.get("_Cutoff", 0.5))
    material = builder.add_material(
        material_name, texture, extras=extras, alpha_mode=alpha_mode, alpha_cutoff=alpha_cutoff,
    )
    builder.add_primitive(f"{cfg['id']} / {cfg['meshName']}", positions, normals, uvs, indices, material)


def export_character(
    hero_id: str,
    game: Path,
    by_path: dict[str, list[dict[str, Any]]],
    bundle_cache: dict[tuple[str, str], UnityPy.Environment],
    output: Path,
    *,
    unit: str | None = None,
    costume: str = "default",
    ui_pose: Any | None = None,
    ui_yaw: float | None = None,
    weapon_cfg: dict[str, Any] | None = None,
    weapon_pose: Any | None = None,
) -> dict[str, Any]:
    _, entries = get_prefab_parts(game, hero_id, by_path, bundle_cache, unit)
    builder = GLBBuilder()
    extracted_parts: list[str] = []
    diffuse_cache: dict[str, bytes | None] = {}
    missing_textures: list[str] = []
    fallback_paths = SAMPLE_TEXTURE_FALLBACKS if hero_id == "104001" else {}
    part_map: dict[str, dict[str, Any]] = {}
    for entry in entries:
        part_map[entry["partName"]] = entry
    hand_matrix = None

    for part_name, entry in sorted(part_map.items()):
        # Shadow proxy is not part of the visible character silhouette.
        if "shadowproxy" in part_name.lower():
            continue
        model_asset = find_model_record(by_path, part_name)
        if not model_asset:
            continue
        asset_path, record = model_asset
        env = bundle_environment(game, record, bundle_cache)
        ptr = env.container.container_dict.get(asset_path)
        if not ptr:
            continue
        asset_file = ptr.deref().assets_file
        if ui_pose is not None and weapon_cfg and weapon_pose is not None and hand_matrix is None:
            bone_path = weapon_cfg["bone"]
            if ui_pose.has_bone(asset_file, bone_path):
                hand_matrix = ui_pose.bone_matrix(asset_file, bone_path)
        expected_renderers = {r.get("name") for r in entry.get("renderers", []) if r.get("name")}
        renderers = []
        for obj in asset_file.objects.values():
            if obj.type.name != "SkinnedMeshRenderer":
                continue
            try:
                renderer = obj.read()
                game_object = renderer.m_GameObject.deref().read()
                if expected_renderers and game_object.m_Name not in expected_renderers:
                    continue
                mesh = renderer.m_Mesh.deref().read()
                if not mesh.m_VertexData or not mesh.m_VertexData.m_VertexCount:
                    continue
                renderers.append((game_object.m_Name, renderer, mesh))
            except Exception:
                continue
        for renderer_name, renderer, mesh in renderers:
            handler = MeshHandler(mesh)
            handler.process()
            if not handler.m_Vertices:
                continue
            import numpy as np

            positions = np.asarray(handler.m_Vertices, dtype=np.float32)
            normals = np.asarray(handler.m_Normals, dtype=np.float32) if handler.m_Normals else np.zeros_like(positions)
            if ui_pose is not None:
                # 角色详情页 Timeline 姿势（例如 anim_109002@UIDetail）：在 Unity 坐标系里
                # 用动画骨骼矩阵 + bindpose 做线性混合蒙皮，再走下面的 X 镜像与绕序修正。
                posed_positions, posed_normals = ui_pose.skin(
                    asset_file, renderer, mesh, handler,
                    positions.astype(np.float64), normals.astype(np.float64),
                )
                positions = posed_positions.astype(np.float32)
                normals = posed_normals.astype(np.float32)
            # Unity is left-handed; mirror X and reverse each triangle to retain outward winding.
            positions[:, 0] *= -1
            normals[:, 0] *= -1
            if handler.m_UV0:
                # UnityPy 的 Texture2D.image 与 Unity 显示上下相反，而 GLTFLoader 通过
                # createImageBitmap(imageOrientation='flipY') 把翻转烘焙进位图（flipY=false，
                # 且 WebGL 对 ImageBitmap 忽略 UNPACK_FLIP_Y_WEBGL），因此这里必须把 V
                # 翻转一次才能与 PNG 行序对应（已用 109002 头部/服装贴图实测确认）。
                uvs = np.asarray(handler.m_UV0, dtype=np.float32)[:, :2].copy()
                uvs[:, 1] = 1.0 - uvs[:, 1]
            else:
                uvs = np.zeros((len(positions), 2), dtype=np.float32)
            submeshes = handler.get_triangles()
            triangles = [triangle for submesh in submeshes for triangle in submesh]
            indices = np.asarray([index for tri in triangles for index in (tri[2], tri[1], tri[0])], dtype=np.uint32)
            if not len(indices):
                continue

            material_obj = None
            if renderer.m_Materials:
                try:
                    material_obj = renderer.m_Materials[0].deref()
                except Exception:
                    material_obj = None
            material_tree: dict[str, Any] = {}
            material_name = ""
            shader_name = ""
            if material_obj is not None:
                try:
                    material_tree = material_obj.read_typetree()
                except Exception:
                    material_tree = {}
                material_name = material_tree.get("m_Name") or ""
                shader_names = shader_name_map(game, by_path, bundle_cache)
                shader_name = shader_names.get(material_tree.get("m_Shader", {}).get("m_PathID"), "")

            tex_envs = dict(material_tree.get("m_SavedProperties", {}).get("m_TexEnvs", [])) if material_tree else {}
            diffuse_pptr = tex_envs.get("_DiffuseMap", {}).get("m_Texture")
            candidates = texture_candidate_paths_for_material(material_name, mesh.m_Name, by_path, fallback_paths)
            texture_path: str | None = None
            texture_obj = None
            if material_obj is not None and diffuse_pptr:
                texture_path, texture_obj, _ = resolve_material_texture(
                    game, diffuse_pptr, material_obj, candidates, by_path, bundle_cache
                )
            if texture_obj is None and candidates:
                first = load_texture_object(game, candidates[0], by_path, bundle_cache)
                if first is not None:
                    texture_path, texture_obj = candidates[0], first

            texture_data = None
            texture_key = None
            if texture_obj is not None:
                texture_key = f"{texture_obj.assets_file.name}:{texture_obj.path_id}"
                if texture_key not in diffuse_cache:
                    try:
                        diffuse_cache[texture_key] = png_bytes_from_image(texture_obj.read().image)
                    except Exception:
                        diffuse_cache[texture_key] = None
                texture_data = diffuse_cache[texture_key]
            if texture_data:
                if texture_key and texture_key in builder.texture_cache:
                    texture = builder.texture_cache[texture_key]
                else:
                    texture = builder.add_texture(texture_data, Path(texture_path).stem if texture_path else mesh.m_Name)
                    if texture_key:
                        builder.texture_cache[texture_key] = texture
            else:
                texture = None
                missing_textures.append(material_name or mesh.m_Name)

            extras = None
            if material_obj is not None and material_tree:
                extras = build_toon_extras(
                    game, material_tree, material_obj, shader_name, texture_obj, texture_path,
                    by_path, bundle_cache,
                    add_texture=lambda png, name: builder.add_shared_texture(name, png, name),
                )
            keywords = set(material_tree.get("m_ValidKeywords") or [])
            floats = dict(material_tree.get("m_SavedProperties", {}).get("m_Floats", [])) if material_tree else {}
            alpha_mode = None
            alpha_cutoff = None
            if "Transparent" in shader_name:
                alpha_mode = "BLEND"
            if "_ALPHATEST_ON" in keywords or "SimpleAlphaTest" in shader_name:
                alpha_mode = "MASK"
                alpha_cutoff = float(floats.get("_Cutoff", 0.5))
            material = builder.add_material(
                material_name or mesh.m_Name, texture,
                extras=extras, alpha_mode=alpha_mode, alpha_cutoff=alpha_cutoff,
            )
            builder.add_primitive(f"{part_name} / {renderer_name}", positions, normals, uvs, indices, material)
        if renderers:
            extracted_parts.append(part_name)

    if not builder.meshes:
        raise ValueError(f"No renderable parts exported for {hero_id}")
    weapon_added = False
    if ui_pose is not None and weapon_cfg and weapon_pose is not None:
        if hand_matrix is None:
            raise ValueError(f"Weapon bone not found in character skeleton: {weapon_cfg['bone']}")
        add_weapon_to_builder(
            builder, game, by_path, bundle_cache, weapon_cfg, weapon_pose,
            hand_matrix, diffuse_cache, missing_textures,
        )
        weapon_added = True
        extracted_parts.append(weapon_cfg["id"])
    # 换装若缺少关键贴图（例如本机未安装对应增量包），不导出残缺 3D，让前端回退到 2D。
    if missing_textures and costume != "default":
        raise ValueError("missing textures: " + ", ".join(missing_textures))
    filename = f"{costume}_ui.glb" if ui_pose is not None else f"{costume}.glb"
    model_path = output / hero_id / filename
    builder.save(model_path)
    # 将游戏材质参数烘焙为标准 VRM MToon 扩展（VRMC_materials_mtoon）与普通反照率贴图，
    # 运行时只使用 @pixiv/three-vrm-materials-mtoon，不再维护自定义 shader。
    convert_glb_file(model_path)
    stat = model_path.stat()
    description: dict[str, Any] = {
        "id": hero_id,
        "costume": costume,
        "file": model_path.relative_to(output.parent).as_posix(),
        "parts": extracted_parts,
        "meshCount": len(builder.meshes),
        "textures": len(builder.textures),
        "bytes": stat.st_size,
        "mtime": int(stat.st_mtime),
        "pose": "bind" if ui_pose is None else "ui",
    }
    if ui_pose is not None:
        description["uiAnimation"] = ui_pose.name
        description["uiClip"] = ui_pose.clip_path
        if ui_yaw is not None:
            description["uiYaw"] = ui_yaw
        if weapon_added and weapon_cfg and weapon_pose is not None:
            description["weapon"] = {
                "id": weapon_cfg["id"],
                "animation": weapon_pose.name,
                "clip": weapon_cfg["clip"],
            }
    if missing_textures:
        description["missingTextures"] = missing_textures
    return description


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=C.GAME_ROOT, help="AzurPromilia_Game 路径")
    parser.add_argument("--index", type=Path, default=C.DATA_DIR / "bundle_index.jsonl", help="bundle_index.jsonl")
    parser.add_argument("--output", type=Path, default=C.DATA_DIR / "models", help="GLB 输出目录")
    parser.add_argument("--ids", nargs="+", default=list(HERO_UNITS), help="待导出的角色 ID（默认全部 24 名）")
    parser.add_argument(
        "--pose",
        action="store_true",
        help="导出游戏内角色页姿势模型（<costume>_ui.glb，仅处理 UI_POSE_CONFIGS 中已核对姿势的角色）",
    )
    args = parser.parse_args(argv)
    if not args.game:
        parser.error("请使用 --game 或设置 AZUR_PROMILIA_GAME")
    game = args.game.resolve()
    output = args.output.resolve()
    if output == game or game in output.parents or output in game.parents:
        parser.error("输出目录不能与游戏目录重叠")
    unknown = [hero_id for hero_id in args.ids if hero_id not in HERO_UNITS]
    if unknown:
        parser.error("未知角色 ID: " + ", ".join(unknown))
    configure()
    _, by_path = read_index(args.index)
    bundle_cache: dict[tuple[str, str], UnityPy.Environment] = {}
    manifest_path = output.parent / "model_manifest.json"
    requested_ids = set(args.ids)
    existing_models: list[dict[str, Any]] = []
    if manifest_path.is_file():
        try:
            existing_models = json.loads(manifest_path.read_text(encoding="utf-8")).get("models", [])
        except (OSError, json.JSONDecodeError):
            existing_models = []
    # Keep models for IDs not being refreshed; replace only the requested pose kind incrementally,
    # so bind-pose (default.glb) and UI-pose (default_ui.glb) manifest entries coexist.
    if args.pose:
        models = [
            model for model in existing_models
            if not (model.get("id") in requested_ids and model.get("pose") == "ui")
        ]
    else:
        models = [
            model for model in existing_models
            if not (model.get("id") in requested_ids and model.get("pose") != "ui")
        ]

    def write_manifest() -> None:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = manifest_path.with_suffix(".json.tmp")
        temp_path.write_text(json.dumps({"models": models}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        temp_path.replace(manifest_path)

    write_manifest()
    failures: list[tuple[str, str, str]] = []
    skipped: list[tuple[str, str, str]] = []
    jobs: list[tuple[str, str, str]] = []
    if args.pose:
        for hero_id in args.ids:
            if hero_id not in UI_POSE_CONFIGS:
                print(f"[SKIP] {hero_id}: 尚未核对游戏内角色页姿势", flush=True)
                continue
            jobs.append((hero_id, HERO_UNITS[hero_id], "default"))
    else:
        for hero_id in args.ids:
            jobs.append((hero_id, HERO_UNITS[hero_id], "default"))
            for costume, unit in COSTUME_UNITS.get(hero_id, {}).items():
                jobs.append((hero_id, unit, costume))
    print(f"Exporting {len(jobs)} model(s) for {len(requested_ids)} character(s)", flush=True)
    for hero_id, unit, costume in jobs:
        try:
            print(f"[START] {hero_id} {costume}", flush=True)
            if args.pose:
                cfg = UI_POSE_CONFIGS[hero_id]
                target_time = float(cfg.get("time", 0.0))
                pose = load_ui_pose(
                    game, by_path, bundle_cache, unit, clip_name=cfg["clip"], target_time=target_time
                )
                weapon_cfg = cfg.get("weapon")
                weapon_pose = None
                if weapon_cfg:
                    weapon_pose = load_pose_clip(
                        game, by_path, bundle_cache, weapon_cfg["clip"], target_time=target_time
                    )
                model = export_character(
                    hero_id, game, by_path, bundle_cache, output, unit=unit, costume=costume,
                    ui_pose=pose, ui_yaw=cfg.get("yaw"), weapon_cfg=weapon_cfg, weapon_pose=weapon_pose,
                )
            else:
                model = export_character(hero_id, game, by_path, bundle_cache, output, unit=unit, costume=costume)
        except Exception as error:
            if costume == "default":
                failures.append((hero_id, costume, str(error)))
                print(f"[FAIL] {hero_id} {costume}: {error}", file=sys.stderr)
            else:
                skipped.append((hero_id, costume, str(error)))
                print(f"[WARN] {hero_id} {costume}: 换装 3D 未导出，前端回退 2D：{error}", file=sys.stderr)
            continue
        models.append(model)
        note = f"; missing textures: {', '.join(model['missingTextures'])}" if model.get("missingTextures") else ""
        write_manifest()
        print(f"[OK] {hero_id} {costume} ({model['pose']}): {model['meshCount']} meshes, {model['textures']} textures -> {output / hero_id / Path(model['file']).name}{note}", flush=True)
    print(f"Manifest: {manifest_path} ({len(models)} model(s))")
    if skipped:
        print(f"{len(skipped)} 个换装 3D 未导出（2D 不受影响）：", file=sys.stderr)
        for hero_id, costume, error in skipped:
            print(f"  - {hero_id} {costume}: {error}", file=sys.stderr)
    if failures:
        print(f"{len(failures)} 个默认模型失败:", file=sys.stderr)
        for hero_id, costume, error in failures:
            print(f"  - {hero_id} {costume}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
