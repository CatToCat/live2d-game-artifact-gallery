"""宿舍计划（Dorm3D）3D 资源同步脚本。

数据来源（社区已转换的 glTF/WebP 资产）：
  - 元数据：https://data.nagami.moe/dorm3d/EN/index.json
            https://data.nagami.moe/dorm3d/EN/girls/<slug>.json
  - 资产：  https://azlassets.nagami.moe/EN/<model|image>

产物（全部在已 Git 忽略的 azur_lane/data/dorm3d/ 下）：
  - outfit/<id>.glb      3D 模型（含骨骼、BlendShape、WebP 贴图）
  - outfit/<id>.webp     换装预览
  - char/<slug>.webp     角色头像
  - card/<slug>.webp     房间卡片
  - meta/<slug>.json     原始角色元数据
并生成 viewer/dorm3d_manifest.json 供 3D 查看器读取。

用法：
  python azur_lane/scripts/fetch_dorm3d.py               # 缺什么补什么
  python azur_lane/scripts/fetch_dorm3d.py --force       # 全部重新下载
  python azur_lane/scripts/fetch_dorm3d.py --jobs 6      # 并发下载数（默认 6）
  python azur_lane/scripts/fetch_dorm3d.py --meta-only   # 只更新清单，不下载大文件
"""
import os
import re
import sys
import json
import time
import argparse
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C

DATA_BASE = "https://data.nagami.moe/dorm3d/EN"
ASSET_BASE = "https://azlassets.nagami.moe/EN/"
UA = {"User-Agent": "AzurLaneAssetBot/1.0"}

DORM_DIR = os.path.join(C.DATA_DIR, "dorm3d")
OUTFIT_DIR = os.path.join(DORM_DIR, "outfit")
CHAR_DIR = os.path.join(DORM_DIR, "char")
CARD_DIR = os.path.join(DORM_DIR, "card")
META_DIR = os.path.join(DORM_DIR, "meta")
FURNITURE_DIR = os.path.join(DORM_DIR, "furniture")
ITEM_DIR = os.path.join(DORM_DIR, "item")
POSE_DIR = os.path.join(DORM_DIR, "pose")
ICON_DIR = os.path.join(DORM_DIR, "icon")
MANIFEST = os.path.join(C.VIEWER_DIR, "dorm3d_manifest.json")
DECO_MANIFEST = os.path.join(C.VIEWER_DIR, "dorm3d_deco.json")

# 角色中文名（与 azur_lane/viewer/handbook.json 一致）
ZH_NAMES = {
    20220: "天狼星",
    30221: "能代",
    19903: "安克雷奇",
    10517: "新泽西",
    30707: "大凤",
    49905: "埃吉尔",
    79902: "纳希莫夫海军上将",
    20707: "怨仇",
}

# 换装中文名（按换装 id）
ZH_OUTFITS = {
    202201: "默认装", 202202: "泳装", 202203: "兔女郎",
    302211: "默认装", 302212: "泳装",
    199031: "默认装", 199032: "泳装",
    105171: "便服", 105173: "兔女郎",
    307071: "便服", 307073: "兔女郎",
    499051: "便服", 499053: "兔女郎",
    799021: "睡衣", 799023: "赛车服",
    207071: "睡衣", 207073: "赛车服",
}

_local = threading.local()


def _session():
    if not hasattr(_local, "s"):
        s = requests.Session()
        s.headers.update(UA)
        _local.s = s
    return _local.s


def _get(path, *, stream=False, timeout=(20, 180), retries=6, allow_proxy=True):
    """带重试的 GET。CDN 偶发超时/断流，重试即可。优先直连，失败再走配置的本地代理。"""
    proxy_candidates = [None]
    if allow_proxy and C.USE_PROXY:
        proxy_candidates.append({"http": C.PROXY_HTTP, "https": C.PROXY_HTTP})
    last = None
    for i in range(retries):
        proxies = proxy_candidates[0] if i < retries - 2 or len(proxy_candidates) == 1 else proxy_candidates[1]
        try:
            r = _session().get(path, stream=stream, timeout=timeout, proxies=proxies)
            r.raise_for_status()
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(min(8, 1 + i * 1.5))
    raise RuntimeError(f"下载失败 {path}: {last}")


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(obj, fp, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _glb_size(path):
    """有效 GLB 返回其字节数，否则返回 0。"""
    try:
        with open(path, "rb") as fp:
            head = fp.read(12)
        if len(head) < 12:
            return 0
        magic, ver, length = (int.from_bytes(head[i:i + 4], "little") for i in (0, 4, 8))
        if magic != 0x46546C67 or ver != 2:
            return 0
        return length if length == os.path.getsize(path) else 0
    except OSError:
        return 0


def _meta_json(path):
    try:
        with open(path, encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:  # noqa: BLE001
        return None


def download_file(url, dest, *, validate=None, force=False, label=""):
    """下载到 dest（先写 .part），validate(path) 为真才算成功。"""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if not force and os.path.exists(dest):
        if validate is None or validate(dest):
            return "skip"
    tmp = dest + ".part"
    for attempt in range(5):
        try:
            r = _get(url, stream=True, timeout=(20, 90), retries=3)
            with open(tmp, "wb") as fp:
                for chunk in r.iter_content(64 * 1024):
                    if chunk:
                        fp.write(chunk)
            if validate is not None and not validate(tmp):
                raise IOError(f"校验失败（{os.path.getsize(tmp)} 字节）")
            os.replace(tmp, dest)
            return "ok"
        except Exception as e:  # noqa: BLE001
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            if attempt == 4:
                raise RuntimeError(f"{label or os.path.basename(dest)} 下载失败: {e}") from e
            time.sleep(1 + attempt)
    return "fail"


def fetch_girl_meta(slug, force=False):
    os.makedirs(META_DIR, exist_ok=True)
    path = os.path.join(META_DIR, f"{slug}.json")
    if not force:
        cached = _meta_json(path)
        if cached:
            return cached
    r = _get(f"{DATA_BASE}/girls/{slug}.json", timeout=(20, 60), retries=6)
    data = r.json()
    _write_json(path, data)
    return data


def fetch_index(force=False):
    os.makedirs(META_DIR, exist_ok=True)
    path = os.path.join(META_DIR, "_index.json")
    if not force:
        cached = _meta_json(path)
        if cached:
            return cached
    data = _get(f"{DATA_BASE}/index.json", timeout=(20, 60), retries=6).json()
    _write_json(path, data)
    return data


def _asset_rel_path(model):
    """dorm3dpose/outfit/1.glb -> outfit/1.glb（本地相对 dorm3d/ 的路径）"""
    for prefix in ("dorm3dpose/", "dorm3dmodel/", "dorm3d/"):
        if model.startswith(prefix):
            return model[len(prefix):]
    return model


def _local_model_path(model):
    rel = _asset_rel_path(model)
    if rel.startswith("outfit/"):
        return os.path.join(OUTFIT_DIR, rel[len("outfit/"):])
    if rel.startswith("pose/"):
        return os.path.join(POSE_DIR, rel[len("pose/"):])
    if rel.startswith("furniture/"):
        return os.path.join(FURNITURE_DIR, rel[len("furniture/"):])
    if rel.startswith("item/"):
        return os.path.join(ITEM_DIR, rel[len("item/"):])
    return os.path.join(DORM_DIR, rel)


def build_tasks(index, girls_meta):
    tasks = []
    seen = set()

    def add_task(url, dest, validate=None, label=""):
        if url in seen:
            return
        seen.add(url)
        tasks.append((url, dest, validate, label))

    for g in index["girls"]:
        sid, slug = g["id"], g["slug"]
        meta = girls_meta[slug]
        head = meta.get("head") or g.get("head")
        card = meta.get("card") or g.get("card")
        if head:
            add_task(ASSET_BASE + head, os.path.join(CHAR_DIR, f"{slug}.webp"), None, f"{slug} 头像")
        if card:
            add_task(ASSET_BASE + card, os.path.join(CARD_DIR, f"{slug}.webp"), None, f"{slug} 房间卡片")
        for o in meta.get("outfits", []):
            oid = o["id"]
            if o.get("model"):
                add_task(ASSET_BASE + o["model"], os.path.join(OUTFIT_DIR, f"{oid}.glb"),
                         _glb_size, f"{oid}.glb")
            if o.get("image"):
                add_task(ASSET_BASE + o["image"], os.path.join(OUTFIT_DIR, f"{oid}.webp"),
                         None, f"{oid}.webp")
        # 家具 / 物品 / 姿势动画 / 图标（宿舍装扮模式所需）
        for v in (meta.get("furniture") or {}).values():
            if v.get("model"):
                add_task(ASSET_BASE + v["model"], _local_model_path(v["model"]),
                         _glb_size, f"furniture/{v['id']}.glb")
            if v.get("icon"):
                add_task(ASSET_BASE + v["icon"], os.path.join(ICON_DIR, os.path.basename(v["icon"])),
                         None, f"furniture/{v['id']} icon")
        for it in (meta.get("room") or {}).get("collection", []):
            if it.get("model"):
                add_task(ASSET_BASE + it["model"], _local_model_path(it["model"]),
                         _glb_size, f"item/{it['id']}.glb")
            if it.get("icon"):
                add_task(ASSET_BASE + it["icon"], os.path.join(ICON_DIR, os.path.basename(it["icon"])),
                         None, f"item/{it['id']} icon")
        poses = meta.get("poses") or {}
        for ps in poses.get("anywhere", []):
            if ps.get("clip"):
                add_task(ASSET_BASE + ps["clip"], _local_model_path(ps["clip"]),
                         _glb_size, f"pose/{ps['id']}.glb")
            if ps.get("icon"):
                add_task(ASSET_BASE + ps["icon"], os.path.join(ICON_DIR, os.path.basename(ps["icon"])),
                         None, f"pose/{ps['id']} icon")
        for grp in poses.get("furniture", []):
            for ps in grp.get("poses", []):
                if ps.get("clip"):
                    add_task(ASSET_BASE + ps["clip"], _local_model_path(ps["clip"]),
                             _glb_size, f"pose/{ps['id']}.glb")
                if ps.get("icon"):
                    add_task(ASSET_BASE + ps["icon"], os.path.join(ICON_DIR, os.path.basename(ps["icon"])),
                             None, f"pose/{ps['id']} icon")
        for pl in poses.get("places", []):
            for ps in pl.get("poses", []):
                if ps.get("clip"):
                    add_task(ASSET_BASE + ps["clip"], _local_model_path(ps["clip"]),
                             _glb_size, f"pose/{ps['id']}.glb")
                if ps.get("icon"):
                    add_task(ASSET_BASE + ps["icon"], os.path.join(ICON_DIR, os.path.basename(ps["icon"])),
                             None, f"pose/{ps['id']} icon")
    return tasks


def _pack_furniture(meta):
    """家具目录：按 id 列出（保留原顺序，含槽位/稀有度/专属等）"""
    out = []
    for fid, v in (meta.get("furniture") or {}).items():
        glb = _local_model_path(v.get("model") or "")
        out.append({
            "id": v.get("id", int(fid) if str(fid).isdigit() else fid),
            "name": v.get("name") or f"Furniture {fid}",
            "type": v.get("type") or "",
            "rarity": v.get("rarity") or 0,
            "exclusive": bool(v.get("exclusive")),
            "starter": bool(v.get("starter")),
            "zones": v.get("zones") or [],
            "model": f"../data/dorm3d/furniture/{fid}.glb" if glb else "",
            "available": bool(_glb_size(glb)) if glb else False,
            "icon": f"../data/dorm3d/icon/{os.path.basename(v['icon'])}" if v.get("icon") else "",
        })
    return out


def _pack_poses(meta):
    poses = meta.get("poses") or {}

    def pack_pose(ps):
        clip = _local_model_path(ps["clip"]) if ps.get("clip") else ""
        return {
            "id": ps.get("id"),
            "name": ps.get("name") or f"Pose {ps.get('id')}",
            "clip": f"../data/dorm3d/pose/{os.path.basename(ps['clip'])}" if ps.get("clip") else "",
            "available": bool(_glb_size(clip)) if clip else False,
            "icon": f"../data/dorm3d/icon/{os.path.basename(ps['icon'])}" if ps.get("icon") else "",
        }

    out = {
        "anywhere": [pack_pose(p) for p in poses.get("anywhere", [])],
        "furniture": [
            {"furniture": grp.get("furniture"), "poses": [pack_pose(p) for p in grp.get("poses", [])]}
            for grp in poses.get("furniture", [])
        ],
        "places": [
            {"place": pl.get("place"), "poses": [pack_pose(p) for p in pl.get("poses", [])]}
            for pl in poses.get("places", [])
        ],
    }
    return out


def write_manifest(index, girls_meta):
    girls = []
    deco_girls = []
    for g in index["girls"]:
        sid, slug = g["id"], g["slug"]
        meta = girls_meta[slug]
        outfits = []
        for o in meta.get("outfits", []):
            oid = o["id"]
            glb = os.path.join(OUTFIT_DIR, f"{oid}.glb")
            img = os.path.join(OUTFIT_DIR, f"{oid}.webp")
            outfits.append({
                "id": oid,
                "name": o.get("name") or f"Outfit {oid}",
                "zh": ZH_OUTFITS.get(oid, o.get("name") or f"Outfit {oid}"),
                "unlock": o.get("unlock") or "",                "model": f"../data/dorm3d/outfit/{oid}.glb",
                "image": f"../data/dorm3d/outfit/{oid}.webp",
                "bytes": _glb_size(glb),
                "available": bool(_glb_size(glb)),
                "preview": os.path.exists(img),
            })
        head = f"../data/dorm3d/char/{slug}.webp"
        card = f"../data/dorm3d/card/{slug}.webp"
        room = meta.get("room") or {}
        # 主清单：只放首屏必需字段（角色 / 换装）
        girls.append({
            "id": sid,
            "slug": slug,
            "name": g.get("name") or meta.get("name") or slug,
            "zh": ZH_NAMES.get(sid, g.get("name") or slug),
            "nickname": meta.get("nickname") or "",
            "room": g.get("room"),
            "head": head if os.path.exists(os.path.join(CHAR_DIR, f"{slug}.webp")) else "",
            "card": card if os.path.exists(os.path.join(CARD_DIR, f"{slug}.webp")) else "",
            "outfits": outfits,
        })
        # 装扮数据：单独文件，进入装扮模式才加载
        deco_girls.append({
            "id": sid,
            "slug": slug,
            "furniture": _pack_furniture(meta),
            "collection": [
                {
                    "id": it.get("id"),
                    "name": it.get("name") or "",
                    "where": it.get("where") or "",
                    "level": it.get("level") or 0,
                    "icon": f"../data/dorm3d/icon/{os.path.basename(it['icon'])}" if it.get("icon") else "",
                }
                for it in room.get("collection", [])
            ],
            "poses": _pack_poses(meta),
        })
    manifest = {
        "schemaVersion": 1,
        "source": "Azur Lane Dorm3D / converted GLB assets by nagami.moe",
        "girlCount": len(girls),
        "outfitCount": sum(len(x["outfits"]) for x in girls),
        "girls": girls,
    }
    _write_json(MANIFEST, manifest)
    _sync_home_count(manifest)
    write_deco_manifest(deco_girls)
    return manifest


def _sync_home_count(manifest):
    """Keep the landing-page Dorm3D count aligned with its manifest."""
    home = os.path.join(os.path.dirname(C.ROOT), "index.html")
    if not os.path.exists(home):
        return
    try:
        with open(home, encoding="utf-8") as f:
            source = f.read()
        updated = re.sub(
            r'(<span class="tag" id="azur-dorm3d-count">3D 宿舍 · )\d+ 角色 / \d+ 换装(</span>)',
            rf"\g<1>{manifest['girlCount']} 角色 / {manifest['outfitCount']} 换装\g<2>",
            source,
        )
        if updated != source:
            with open(home, "w", encoding="utf-8", newline="") as f:
                f.write(updated)
    except OSError as exc:
        print(f"首页 3D 宿舍数量同步跳过：{exc}", flush=True)


def write_deco_manifest(girls):
    """宿舍装扮数据（家具/物品/姿势/槽位）拆到独立文件，主清单保持轻量。
    进入装扮模式时才按需加载，避免拖慢首屏。"""
    deco = {
        "schemaVersion": 1,
        "girls": girls,
    }
    _write_json(DECO_MANIFEST, deco)
    return deco


def main():
    ap = argparse.ArgumentParser(description="同步 Dorm3D 3D 模型与预览图")
    ap.add_argument("--force", action="store_true", help="忽略本地已有文件，全部重新下载")
    ap.add_argument("--meta-only", action="store_true", help="只拉取元数据并重建清单")
    ap.add_argument("--jobs", type=int, default=6, help="并发下载数（默认 6）")
    args = ap.parse_args()

    for d in (OUTFIT_DIR, CHAR_DIR, CARD_DIR, META_DIR, FURNITURE_DIR, ITEM_DIR, POSE_DIR, ICON_DIR):
        os.makedirs(d, exist_ok=True)

    print("拉取角色索引与元数据…", flush=True)
    index = fetch_index(force=True)
    girls_meta = {}
    for g in index["girls"]:
        slug = g["slug"]
        girls_meta[slug] = fetch_girl_meta(slug, force=args.force)
        print(f"  {slug}: {len(girls_meta[slug].get('outfits', []))} 套换装", flush=True)

    manifest = write_manifest(index, girls_meta)
    print(f"清单：{manifest['girlCount']} 名角色 / {manifest['outfitCount']} 套换装 -> {MANIFEST}", flush=True)

    if args.meta_only:
        return

    tasks = build_tasks(index, girls_meta)
    total = len(tasks)
    done = 0
    errors = []
    lock = threading.Lock()

    def run(task):
        url, dest, validate, label = task
        validate_fn = validate if validate is not None else (lambda p: os.path.getsize(p) > 0)
        return label, download_file(url, dest, validate=validate_fn, force=args.force, label=label)

    print(f"开始下载 {total} 个文件（并发 {args.jobs}）…", flush=True)
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futures = [ex.submit(run, t) for t in tasks]
        for fut in as_completed(futures):
            try:
                label, status = fut.result()
                with lock:
                    done += 1
                    print(f"  [{done}/{total}] {status}: {label}", flush=True)
            except Exception as e:  # noqa: BLE001
                errors.append(str(e))
                with lock:
                    done += 1
                    print(f"  [{done}/{total}] ERROR: {e}", flush=True)

    write_manifest(index, girls_meta)
    if errors:
        print(f"完成，但有 {len(errors)} 个失败：", flush=True)
        for e in errors:
            print("  -", e, flush=True)
        sys.exit(1)
    print("全部完成。", flush=True)


if __name__ == "__main__":
    main()
