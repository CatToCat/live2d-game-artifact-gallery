"""从本地 UnityFS 资源包提取角色图片；不会修改客户端文件。"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import UnityPy
from UnityPy.files import BundleFile
import UnityPy.helpers.ArchiveStorageManager as archive

import config as C
from gen_thumbs import add_thumbs

KEY = b"z4l23bh5#35h&321"
SIGNATURE = b"#$manjuuunity*!@"
ID_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
# Soul-essence art carries its own index instead of a hero id (e.g. _0_198).
SOUL_ART_RE = re.compile(
    r"tex_(?:icon_soulessencel|icon_soulessence_face|"
    r"pic_soulessences_(?:select|notselect|middle_size))_")
SOUL_TAIL_RE = re.compile(r"_(\d{2,3})$")


def configure():
    archive.UNITY3D_SIGNATURE = SIGNATURE
    UnityPy.set_assetbundle_decrypt_key(KEY)
    UnityPy.config.FALLBACK_UNITY_VERSION = C.UNITY_FALLBACK_VERSION
    BundleFile.parse_version = lambda self: (2022, 3, 62)


UNITYFS = re.compile(rb"UnityFS\x00")


def split_parts(data):
    """按 UnityFS 头切分：YooAsset 会把多个 UnityFS 首尾拼接进同一文件，UnityPy 只读第一段。
    返回各段 bytes；找不到 UnityFS 头时把整个文件当作一段。"""
    offsets = [m.start() for m in UNITYFS.finditer(data)] or [0]
    return [data[start:end] for start, end in zip(offsets, offsets[1:] + [len(data)])]


def load_parts(path):
    """逐段加载 .r。"""
    for part in split_parts(path.read_bytes()):
        yield UnityPy.load(part)


def classify(path):
    p = path.lower().replace("\\", "/")
    name = p.rsplit("/", 1)[-1]
    match = ID_RE.search(name)
    if not p.endswith((".png", ".jpg", ".jpeg", ".tga")):
        return None
    if match and "/ui/" in p and (
            "herohead" in p or
            "herograde" in p or "tex_hero_grade_" in name or
            re.match(r"tex_icon_hero_(?:[lms]|get|bgfull|gacha|face|clothing_get)_", name) or
            re.match(r"tex_gacha_select_chara_", name) or
            re.match(r"tex_mall_shop_fashion_left_hero_", name) or
            "portrait" in p):
        return match.group(1)
    if "/ui/" in p and SOUL_ART_RE.match(name):
        # Soul-essence illustrations without a hero id keep their own index,
        # prefixed so the two id spaces never look alike in the gallery.
        if match:
            return match.group(1)
        tail = SOUL_TAIL_RE.search(Path(name).stem)
        if tail:
            return f"soul-{tail.group(1)}"
    return None


def research_category(path):
    """Catalog Live2D/animation references, even when they are not images."""
    low = path.replace("\\", "/").lower()
    if "/live2d/" in low or ".moc3" in low or ".motion3" in low or ".cubism" in low:
        return "live2d"
    if "/animation/" in low and low.endswith((".anim", ".controller", ".overridecontroller")):
        return "animation"
    return None


def image_kind(path, fallback="portrait"):
    low = path.replace("\\", "/").lower()
    name = low.rsplit("/", 1)[-1]
    if "/live2d/" in low:
        return "live2d-texture"
    if "soulessence" in low:
        return "魂粹图"
    if "herohead" in low or re.match(r"tex_icon_hero_(?:[lms]|face|gacha|get)_", name):
        return "头像/角色图标"
    if "shopfashionimage" in low:
        return "时装/商城图"
    if "herograde" in low:
        return "角色界面图"
    if "portrait" in low:
        return "立绘候选"
    return "图片"


def extract_bundle(path, outdir):
    with path.open("rb") as f:
        if f.read(8) != b"UnityFS\0":
            return [], {"live2d": [], "animations": []}
    candidates = {}
    refs = {"live2d": [], "animations": []}
    envs = list(load_parts(path))
    for obj in (o for env in envs for o in env.objects):
        if obj.type.name != "AssetBundle":
            continue
        for asset_path, info in obj.read().m_Container:
            category = research_category(asset_path)
            kind = image_kind(asset_path)
            hero = classify(asset_path)
            if not hero and category == "live2d" and asset_path.lower().endswith((".png", ".jpg", ".jpeg", ".tga")):
                hero_match = ID_RE.search(asset_path)
                if hero_match:
                    hero = hero_match.group(1)
                    kind = "live2d-texture"
            if category:
                hero_match = ID_RE.search(asset_path)
                refs["animations" if category == "animation" else "live2d"].append({
                    "id": hero_match.group(1) if hero_match else "unknown",
                    "bundle": path.name,
                    "asset_path": asset_path,
                    "status": "reference-only",
                })
            if not hero or info.asset.m_FileID != 0:
                continue
            try:
                obj_type = info.asset.deref().type.name
            except Exception as exc:
                print(f"  无法解析 {asset_path}: {exc}", file=sys.stderr)
                continue
            if obj_type in ("Sprite", "Texture2D"):
                candidates.setdefault(asset_path, []).append((hero, info.asset, obj_type, kind))
    results = []
    for asset_path, pointers in candidates.items():
        # A container can reference both a Sprite and its Texture2D; prefer
        # the cropped Sprite over the full atlas and fall back if it fails.
        pointers.sort(key=lambda pair: pair[2] != "Sprite")
        for hero, pointer, _, kind in pointers:
            try:
                asset = pointer.read()
                image = asset.image
                if image is None or min(image.size) < 2:
                    continue
                # Asset path hash prevents collisions between variants and bundles.
                stem = re.sub(r"[^a-zA-Z0-9_.-]", "_", Path(asset_path).stem)
                suffix = hashlib.sha256(asset_path.lower().encode()).hexdigest()[:10]
                filename = f"{kind}/{hero}/{stem}-{suffix}.png"
                destination = outdir / filename
                destination.parent.mkdir(parents=True, exist_ok=True)
                image.save(destination)
                results.append({"id": hero, "name": Path(asset_path).stem, "kind": kind,
                                "source": asset_path, "image": filename})
                break
            except Exception as exc:
                print(f"  跳过 {asset_path}: {exc}", file=sys.stderr)
    return results, refs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=C.GAME_ROOT, help="AzurPromilia_Game 路径")
    parser.add_argument("--scope", choices=("base", "incr", "both"), default="both")
    parser.add_argument("--limit", type=int, default=0, help="每个目录最多扫描的包数；0 表示全部")
    parser.add_argument("--output", type=Path, default=C.DATA_DIR, help="输出目录（禁止指向游戏目录）")
    args = parser.parse_args(argv)
    if args.game is None:
        parser.error("请使用 --game 或设置 AZUR_PROMILIA_GAME 指定游戏目录")
    if args.limit < 0:
        parser.error("--limit 必须大于等于 0")
    game = args.game.resolve()
    output = args.output.resolve()
    if output == game or game in output.parents or output in game.parents:
        parser.error("输出目录不能与游戏目录重叠")
    dirs = C.bundle_dirs(game)
    scopes = ("base", "incr") if args.scope == "both" else (args.scope,)
    missing = [str(dirs[s]) for s in scopes if not dirs[s].is_dir()]
    if missing:
        parser.error("找不到资源目录: " + ", ".join(missing))
    configure()
    outdir = output / "paintings"
    # Existing entries survive incremental runs and limited scans.
    manifest_path = output / "manifest.json"
    # 研究用的 Live2D/动画路径引用单独存放，画廊只需要体积小得多的图片清单
    refs_path = output / "asset_refs.json"

    def read_json(path):
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    try:
        existing = read_json(manifest_path)
        # 旧版把引用和图片条目一起写在 manifest.json 里
        old_refs = read_json(refs_path) or existing
        items = {x["source"].lower(): x for x in existing.get("items", [])}
        references = {category: {(x["bundle"], x["asset_path"]): x for x in old_refs.get(category, [])}
                      for category in ("live2d", "animations")}
    except (ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"无法读取原清单，不会覆盖: {exc}")
    errors = 0
    for scope in scopes:
        files = sorted(dirs[scope].glob("*.r"))
        if args.limit:
            files = files[:args.limit]
        print(f"扫描 {scope}: {len(files)} 个文件", flush=True)
        for i, path in enumerate(files, 1):
            try:
                found, refs = extract_bundle(path, outdir)
                for item in found:
                    items[item["source"].lower()] = item
                for category, values in refs.items():
                    for ref in values:
                        references[category][(ref["bundle"], ref["asset_path"])] = ref
            except Exception as exc:
                errors += 1
                print(f"  失败 {path.name}: {exc}", file=sys.stderr)
            if i % 200 == 0:
                print(f"  {i}/{len(files)}，图片 {len(items)}，失败 {errors}", flush=True)
    output.mkdir(parents=True, exist_ok=True)
    # 先写引用再写清单：中途失败时，下次仍能从旧清单或新引用文件里读回引用
    write_json(refs_path, {
        "live2d": sorted(references["live2d"].values(), key=lambda x: (x["id"], x["asset_path"])),
        "animations": sorted(references["animations"].values(), key=lambda x: (x["id"], x["asset_path"])),
    })
    ordered = sorted(items.values(), key=lambda x: (x["id"], x["name"]))
    made = add_thumbs(ordered, output)
    write_json(manifest_path, {"items": ordered})
    print(f"完成：{len(items)} 个图片条目（新缩略图 {made} 张），{errors} 个包读取失败；{manifest_path}")
    return 1 if errors else 0


def write_json(path, value):
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temp.replace(path)


if __name__ == "__main__":
    sys.exit(main())
