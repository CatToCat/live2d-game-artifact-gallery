"""提取 bundle 中自包含的 Spine .skel/.atlas/贴图组。

不假定所有 AnimationClip 都是角色动画；仅当同一 UnityFS bundle 里能配到
skel、atlas 及 atlas 声明的所有页面时，才写出可供运行时验证的完整组。
"""
import argparse
import json
import re
from pathlib import Path

import UnityPy

import config as C
from extract_assets import configure, load_parts

ID_RE = re.compile(r"(?<!\d)(\d{5,6})(?!\d)")
VERSION_RE = re.compile(rb"([34]\.\d+\.\d+)")


def bytes_from_text_asset(value):
    raw = value.m_Script
    return raw.encode("utf-8", "surrogateescape") if isinstance(raw, str) else bytes(raw)


def atlas_page_names(atlas_bytes):
    pages = []
    for line in atlas_bytes.decode("utf-8", "replace").lstrip("\ufeff").splitlines():
        candidate = line.strip()
        if candidate.lower().endswith((".png", ".jpg", ".jpeg")) and candidate not in pages:
            pages.append(candidate.replace("\\", "/").rsplit("/", 1)[-1])
    return pages


def spine_version(skel_bytes):
    match = VERSION_RE.search(skel_bytes[:96])
    return match.group(1).decode("ascii") if match else "unknown"


def atlas_export_scale(atlas_bytes):
    match = re.search(rb"(?im)^\s*scale\s*:\s*([0-9.]+)", atlas_bytes)
    return float(match.group(1)) if match else 1.0


def collect_bundle(envs):
    """Return (complete sets, incomplete skeleton diagnostics) from one bundle."""
    texts, textures = {}, {}
    for obj in (o for env in envs for o in env.objects):
        try:
            if obj.type.name == "TextAsset":
                asset = obj.read()
                name = str(asset.m_Name)
                texts[name.lower()] = (name, bytes_from_text_asset(asset))
            elif obj.type.name == "Texture2D":
                asset = obj.read()
                image = getattr(asset, "image", None)
                if image is not None:
                    textures[str(asset.m_Name).lower()] = image
        except Exception:
            continue

    sets = []
    incomplete = []
    for lower_name, (skel_name, skel_bytes) in texts.items():
        if not (lower_name.endswith(".skel") or lower_name.endswith(".skel.bytes")):
            continue
        stem = re.sub(r"\.skel(?:\.bytes)?$", "", skel_name, flags=re.I)
        atlas_pair = texts.get((stem + ".atlas").lower()) or texts.get((stem + ".atlas.txt").lower())
        if not atlas_pair:
            incomplete.append({"skeleton": skel_name, "reason": "atlas not found in same bundle"})
            continue
        atlas_name, atlas_bytes = atlas_pair
        page_names = atlas_page_names(atlas_bytes)
        pages = {}
        missing = []
        for page in page_names:
            image = textures.get(page.lower()) or textures.get(Path(page).stem.lower())
            if image is None:
                missing.append(page)
            else:
                pages[page] = image
        if not page_names or missing:
            incomplete.append({"skeleton": skel_name,
                               "reason": "atlas declares no pages" if not page_names else "missing texture pages",
                               "missing_pages": missing})
            continue
        id_match = ID_RE.search(skel_name)
        resource_id = id_match.group(1) if id_match else "other-" + re.sub(r"[^a-zA-Z0-9_-]", "_", stem)
        sets.append({
            "id": resource_id, "stem": stem,
            "skel_name": skel_name, "skel": skel_bytes,
            "atlas_name": atlas_name, "atlas": atlas_bytes,
            "pages": pages, "version": spine_version(skel_bytes),
            "atlas_scale": atlas_export_scale(atlas_bytes),
        })
    return sets, incomplete


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=C.GAME_ROOT)
    parser.add_argument("--scope", choices=("base", "incr", "both"), default="both")
    parser.add_argument("--packages", nargs="+",
                        default=["default_package", "raw_streaming_package", "raw_nostreaming_package", "raw_base_package", "static_package"],
                        help="要扫描的 YooAsset 包（默认扫描所有常见包）")
    parser.add_argument("--limit", type=int, default=0, help="每个资源目录最多扫描 N 个包")
    parser.add_argument("--bundle", action="append", default=[], help="只处理指定 bundle 文件名，可重复")
    parser.add_argument("--reset", action="store_true", help="清空旧清单重新全量生成")
    args = parser.parse_args(argv)
    if args.game is None:
        parser.error("请使用 --game 或设置 AZUR_PROMILIA_GAME 指定游戏目录")
    roots = {package: C.bundle_dirs(args.game.resolve(), package) for package in args.packages}
    scopes = ("base", "incr") if args.scope == "both" else (args.scope,)
    configure()
    output = C.DATA_DIR / "spine"
    manifest_path = C.DATA_DIR / "spine_manifest.json"
    index = {}
    incomplete = []
    failures = 0
    scanned = 0
    # 保留既有清单中不在此次扫描范围内的条目（支持断点与增量更新）
    if manifest_path.exists() and not args.reset:
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            refresh_bundles = set(args.bundle) if args.bundle else None
            refresh_scopes = set(scopes) if not args.bundle and not args.limit else None
            for record in existing.get("items", []):
                if refresh_bundles is not None:
                    if record.get("bundle") in refresh_bundles:
                        continue
                elif refresh_scopes is not None:
                    if record.get("scope") in refresh_scopes:
                        continue
                index[(record["id"], record["stem"])] = record
            incomplete.extend(item for item in existing.get("incomplete", [])
                              if (refresh_bundles and item.get("bundle") not in refresh_bundles)
                              or (refresh_scopes and item.get("scope") not in refresh_scopes))
        except (ValueError, KeyError, TypeError) as exc:
            raise SystemExit(f"无法读取原清单，不会覆盖: {exc}")
    for scope in scopes:
        for package, dirs in roots.items():
            files = sorted(dirs[scope].glob("*.r"))
            if args.bundle:
                wanted = set(args.bundle)
                files = [p for p in files if p.name in wanted]
            elif args.limit:
                files = files[:args.limit]
            if not files:
                continue
            print(f"扫描 {scope}/{package}: {len(files)} 个文件", flush=True)
            for path in files:
                try:
                    with path.open("rb") as stream:
                        if stream.read(8) != b"UnityFS\0":
                            scanned += 1
                            continue
                    resources, diagnostics = collect_bundle(list(load_parts(path)))
                    incomplete.extend({**entry, "bundle": path.name, "scope": scope, "package": package}
                                      for entry in diagnostics)
                    for resource in resources:
                        # Incremental bundles are processed after base and take precedence.
                        key = (resource["id"], resource["stem"])
                        record = {k: v for k, v in resource.items() if k not in ("skel", "atlas", "pages")}
                        record.update({"bundle": path.name, "scope": scope, "package": package,
                                       "pages": list(resource["pages"])})
                        rel_dir = Path(resource["id"]) / resource["stem"]
                        target = output / rel_dir
                        target.mkdir(parents=True, exist_ok=True)
                        (target / (resource["stem"] + ".skel")).write_bytes(resource["skel"])
                        (target / (resource["stem"] + ".atlas")).write_bytes(resource["atlas"])
                        for page_name, image in resource["pages"].items():
                            image.save(target / Path(page_name).name)
                        record["directory"] = rel_dir.as_posix()
                        index[key] = record
                except Exception as exc:
                    failures += 1
                    print(f"  读取失败 {path.name}: {exc}", flush=True)
                scanned += 1
                if scanned % 200 == 0:
                    print(f"  {scanned} scanned; complete Spine sets={len(index)}; incomplete skeletons={len(incomplete)}; failed={failures}", flush=True)

    C.DATA_DIR.mkdir(parents=True, exist_ok=True)
    result = {"items": sorted(index.values(), key=lambda x: (x["id"], x["stem"])),
              "incomplete": incomplete}
    tmp = manifest_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(manifest_path)
    print(f"完成：{len(index)} 套完整 Spine，{len(incomplete)} 个未配对骨骼，{failures} 个包读取失败；{manifest_path}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
