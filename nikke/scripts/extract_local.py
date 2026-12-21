"""从本地游戏客户端缓存解包 NIKKE Spine 资源（技能演出 / 活动 / 剧情场景）。

数据源：<NIKKE_LOCAL_ASSETS>/naps/<hash前2位>/<md5>  （旧版客户端的 content-addressed 缓存）
  - 文件头 "UnityFS" = 明文 Unity 包，UnityPy 直接解
  - 文件头 "NKAB"    = NIKKE 私有加密包（v4，无公开解密器，跳过；见 ../NKAB_ENCRYPTION.md）
常规立绘 fb / cover / aim 几乎都在 NKAB 包里，需从 CDN 拉取（fetch_nikke.py）。

对每个含 TextAsset(*.skel) 的明文包，提取 .skel / .atlas 和 atlas 引用的 Texture2D，
按 skel 名归类到 data/{id}/[skillcut|cover|aim]/：
  c233_00_skillcut        -> id=c233,    pose=skillcut
  c101_01_skillcut        -> id=c101_01, pose=skillcut（皮肤）
  c010_cover_00           -> id=c010,    pose=cover
  EventScene_LifeAgain_01 -> id=eventscene_lifeagain_01, pose=fb
已存在的 skel 跳过，可断点续跑。

用法：
  python extract_local.py                 # 扫全部桶
  python extract_local.py --buckets 00 01 # 只扫指定桶
  python extract_local.py --limit 30      # 前 N 个桶（快速验证）
"""
import os
import re
import argparse
from collections import Counter

import UnityPy

import config as C
from common import nonempty, atlas_pages


def classify(skel_name):
    """由 skel 文件名解析出 (id, pose, stem)，输出命名与 Nikke-db 对齐。"""
    stem = skel_name[:-5] if skel_name.endswith(".skel") else skel_name

    m = re.match(r"^(c\d{3})(?:_(\d{2}))?_skillcut$", stem)
    if m:
        cid, skin = m.groups()
        return (f"{cid}_{skin}" if skin and skin != "00" else cid), "skillcut", stem

    m = re.match(r"^(c\d{3})(?:_(\d{2}))?(?:_(cover|aim))?$", stem)
    if m:
        cid, skin, pose = m.groups()
        return (f"{cid}_{skin}" if skin and skin != "00" else cid), pose or "fb", stem

    m = re.match(r"^(.+?)_(cover|aim)_\d{2}$", stem)
    if m:
        return m.group(1), m.group(2), stem

    # EventScene / liberation / MVG / Glass 等：整体作为一个 id
    return stem.lower(), "fb", stem


def text_bytes(data):
    raw = data.m_Script
    return raw.encode("utf-8", "surrogateescape") if isinstance(raw, str) else raw


def extract_bundle(src, stats):
    """解一个 UnityFS 包（路径或 bytes）；含 skel 则写出整套 Spine 资源。"""
    try:
        env = UnityPy.load(src)
    except Exception:
        stats["load_fail"] += 1
        return

    texts, textures = {}, {}
    for obj in env.objects:
        kind = obj.type.name
        if kind not in ("TextAsset", "Texture2D"):
            continue
        try:
            data = obj.read()
        except Exception:
            continue
        if kind == "TextAsset":
            texts[data.m_Name] = data
        else:
            textures[data.m_Name] = data

    for skel_name in [n for n in texts if n.endswith(".skel")]:
        cid, pose, stem = classify(skel_name)
        atlas = texts.get(stem + ".atlas")
        if atlas is None:
            # 有些包的 atlas 名和 skel 不一致；包里只有一个 atlas 时直接用它
            cands = [n for n in texts if n.endswith(".atlas")]
            atlas = texts[cands[0]] if len(cands) == 1 else None
        if atlas is None:
            stats["no_atlas"] += 1
            continue

        odir = os.path.join(C.DATA_DIR, cid) if pose == "fb" else os.path.join(C.DATA_DIR, cid, pose)
        skel_out = os.path.join(odir, stem + ".skel")
        if nonempty(skel_out):
            stats["skipped"] += 1
            continue
        os.makedirs(odir, exist_ok=True)

        atlas_data = text_bytes(atlas)
        missing = False
        for png in atlas_pages(atlas_data):
            tex = textures.get(png[:-4]) or textures.get(png)
            if tex is None:
                missing = True
                continue
            tex.image.save(os.path.join(odir, png))
        with open(os.path.join(odir, stem + ".atlas"), "wb") as f:
            f.write(atlas_data)
        # skel 最后写：它是"已提取"的标记，中途失败下次会重来
        with open(skel_out, "wb") as f:
            f.write(text_bytes(texts[skel_name]))

        stats["tex_missing"] += missing
        stats["spine"] += 1
        stats["ids"].add(cid)


def scan_naps(naps, buckets, stats):
    for i, bucket in enumerate(buckets, 1):
        d = os.path.join(naps, bucket)
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            path = os.path.join(d, name)
            try:
                with open(path, "rb") as f:
                    head = f.read(7)
            except OSError:
                continue
            if head[:4] == b"NKAB":
                stats["nkab"] += 1
            elif head == b"UnityFS":
                stats["unityfs"] += 1
                extract_bundle(path, stats)
        print(f"  [{i}/{len(buckets)}] 桶 {bucket}  明文 {stats['unityfs']}  NKAB {stats['nkab']}  "
              f"Spine {stats['spine']}  条目 {len(stats['ids'])}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="从本地客户端 naps 缓存解包 Spine 资源")
    ap.add_argument("--buckets", nargs="*", help="只扫描指定桶（如 00 01）")
    ap.add_argument("--limit", type=int, default=0, help="只扫前 N 个桶")
    args = ap.parse_args()

    naps = os.path.join(C.LOCAL_ASSETS, "naps")
    if not os.path.isdir(naps):
        print(f"找不到本地缓存目录: {naps}\n请把环境变量 NIKKE_LOCAL_ASSETS 指向包含 naps/ 的目录")
        return
    buckets = args.buckets or sorted(os.listdir(naps))
    if args.limit:
        buckets = buckets[: args.limit]

    stats = Counter()
    stats["ids"] = set()
    scan_naps(naps, buckets, stats)

    print("\n=== 解包完成 ===")
    print(f"明文包 {stats['unityfs']}  NKAB 加密 {stats['nkab']}  加载失败 {stats['load_fail']}")
    print(f"新提取 Spine {stats['spine']} 套  已存在跳过 {stats['skipped']}  涉及条目 {len(stats['ids'])}")
    print(f"缺贴图 {stats['tex_missing']}  无 atlas {stats['no_atlas']}")


if __name__ == "__main__":
    main()
