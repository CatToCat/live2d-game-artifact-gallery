"""生成查看器清单 viewer/nikke_manifest.json，并把数量同步到 index.html / README.md。

扫描 data/<id>/，每个目录识别四种姿态（目录里实际有 .skel + .atlas 即算）：
    fb       : <id>/             立绘全身（活动 / 剧情场景也放这里）
    cover    : <id>/cover/       半身（掩体）
    aim      : <id>/aim/         瞄准
    skillcut : <id>/skillcut/    技能演出（仅本地解包才有）
每套读取 skel 头部识别 Spine 版本（4.0 / 4.1），前端据此选择运行时。
封面另存一份 WebP 缩略图到 data/_thumbs/（卡片用，增量；不再使用的旧缩略图自动清理）。
"""
import os
import re
import json
import glob
from collections import Counter

import config as C
from common import nonempty, read_atlas_pages

PAGE_POSES = ("fb", "cover", "aim", "skillcut")
VERSION_RE = re.compile(rb"([34]\.[0-9]+\.[0-9]+)")
THUMBS_DIR = os.path.join(C.DATA_DIR, "_thumbs")
# 卡片图区约 211px 高（230px 减内边距），按 2x 高分屏取 440；宽给到 2 倍，横幅场景图也够用。
# 128px 的小头像不放大，只转格式
THUMB_BOX = (880, 440)
THUMB_QUALITY = 85


def detect_version(skel_path):
    """读 skel 头部，返回主次版本，如 '4.0' / '4.1'。"""
    try:
        with open(skel_path, "rb") as f:
            m = VERSION_RE.search(f.read(64))
        if m:
            return ".".join(m.group(1).decode().split(".")[:2])
    except OSError:
        pass
    return "4.1"


def find_pose(rdir, pose):
    """返回该姿态的描述，找不到返回 None。

    不假设固定文件名，直接取目录里实际存在的 skel / atlas，以兼容 Nikke-db 命名
    （{id}_00）和本地解包命名（{id}_00_skillcut、EventScene_* 等）。
    """
    pdir = rdir if pose == "fb" else os.path.join(rdir, pose)
    skels = sorted(glob.glob(os.path.join(pdir, "*.skel")))
    atlases = sorted(glob.glob(os.path.join(pdir, "*.atlas")))
    if not skels or not atlases:
        return None
    skel = skels[0]
    same = os.path.splitext(skel)[0] + ".atlas"
    atlas = same if os.path.exists(same) else atlases[0]
    return {
        "sub": "" if pose == "fb" else pose,
        "skel": os.path.basename(skel),
        "atlas": os.path.basename(atlas),
        "pages": read_atlas_pages(atlas),
        "version": detect_version(skel),
    }


def load_names():
    """id -> 显示名。先取现有 manifest（保留历史名字），再用 l2d.json 索引覆盖。"""
    names = {}
    if os.path.exists(C.MANIFEST_PATH):
        with open(C.MANIFEST_PATH, encoding="utf-8") as f:
            for c in json.load(f).get("characters", []):
                if c.get("name") and c["name"] != c["id"]:
                    names[c["id"]] = c["name"]
    if os.path.exists(C.INDEX_CACHE):
        with open(C.INDEX_CACHE, encoding="utf-8") as f:
            for e in json.load(f):
                if e.get("name"):
                    names[e["id"]] = e["name"]
                    if e.get("f"):
                        names[e["f"].lower()] = e["name"]
    return names


def categorize(cid):
    """character 角色 / event 活动剧情 / story 主线过场 / misc 其它。"""
    i = cid.lower()
    if re.match(r"^c\d{3}(_\d+)?$", i):
        return "character"
    if i.startswith("eventscene"):
        return "event"
    if (i.startswith(("chapter", "mvg", "liberation", "timeline"))
            or "glass" in i or "chap" in i or "anarchyorr" in i):
        return "story"
    return "misc"


def cover_url(cid, pose_info):
    """封面优先用渲染好的头像 _icon.png，否则退回姿态首张贴图（可能是 atlas 碎片）。"""
    if nonempty(os.path.join(C.DATA_DIR, cid, "_icon.png")):
        return f"../data/{cid}/_icon.png"
    if pose_info.get("pages"):
        sub = pose_info["sub"]
        prefix = f"../data/{cid}/{sub}/" if sub else f"../data/{cid}/"
        return prefix + pose_info["pages"][0]
    return None


def make_thumb(rel, Image):
    """data/<rel> -> data/_thumbs/<rel>.webp，已比原图新则跳过。返回 (缩略图相对 data/ 的路径, 是否新生成)。"""
    out = "_thumbs/" + os.path.splitext(rel)[0] + ".webp"
    src, dst = os.path.join(C.DATA_DIR, rel), os.path.join(C.DATA_DIR, out)
    if os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(src):
        return out, False
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with Image.open(src) as im:
        im = im.convert("RGBA") if im.mode not in ("RGB", "RGBA") else im
        im.thumbnail(THUMB_BOX, Image.Resampling.LANCZOS, reducing_gap=3.0)
        im.save(dst + ".tmp", "WEBP", quality=THUMB_QUALITY, method=4)
    os.replace(dst + ".tmp", dst)
    return out, True


def add_thumbs(chars):
    """为封面生成 WebP 缩略图写入 thumb 字段（失败则不写，查看器用原图 cover），并清理不再使用的旧缩略图。"""
    try:
        from PIL import Image
    except ImportError:
        print("未安装 Pillow，跳过封面缩略图（列表卡片直接用原图）")
        return
    keep, made = set(), 0
    for c in chars:
        if not c["cover"]:
            continue
        rel = c["cover"].removeprefix("../data/")
        try:
            out, new = make_thumb(rel, Image)
        except Exception as e:
            print(f"  缩略图失败 {rel}: {e}")
            continue
        c["thumb"] = "../data/" + out
        keep.add(os.path.normcase(os.path.normpath(os.path.join(C.DATA_DIR, out))))
        made += new
    # 换了封面、条目已删除或中断留下 .tmp 的缩略图
    for root, _, files in os.walk(THUMBS_DIR, topdown=False):
        for f in files:
            path = os.path.join(root, f)
            if os.path.normcase(os.path.normpath(path)) not in keep:
                os.remove(path)
        if root != THUMBS_DIR and not os.listdir(root):
            os.rmdir(root)
    print(f"封面缩略图 {len(keep)} 张（新生成 {made}）")


def sync_counts(n_total, cats):
    """把实际数量回写到 index.html 与 README.md。"""
    repo = os.path.dirname(C.BASE)
    n_chars = cats.get("character", 0)
    rules = {
        "index.html": [
            (r'(<span class="tag" id="nikke-all-count">全部 · )\d+(</span>)', rf"\g<1>{n_total}\g<2>"),
            (r'(<span class="tag" id="nikke-character-count">角色 · )\d+(</span>)', rf"\g<1>{n_chars}\g<2>"),
            (r'(<span class="tag" id="nikke-event-count">活动 · )\d+(</span>)', rf"\g<1>{cats.get('event', 0)}\g<2>"),
            (r'(<span class="tag" id="nikke-story-count">剧情 · )\d+(</span>)', rf"\g<1>{cats.get('story', 0)}\g<2>"),
            (r'(<span class="tag" id="nikke-misc-count">其它 · )\d+(</span>)', rf"\g<1>{cats.get('misc', 0)}\g<2>"),
        ],
        "README.md": [
            (r"(首页记录为 )\d+( 套 Spine、)\d+( 套角色资源)", rf"\g<1>{n_total}\g<2>{n_chars}\g<3>"),
        ],
    }
    for name, subs in rules.items():
        path = os.path.join(repo, name)
        if not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            src = f.read()
        out = src
        for pat, rep in subs:
            out = re.sub(pat, rep, out)
        if out != src:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(out)
            print(f"  计数已同步: {name}")


def main():
    if not os.path.isdir(C.DATA_DIR):
        print("无 data 目录")
        return
    names = load_names()
    chars = []
    for cid in sorted(os.listdir(C.DATA_DIR)):
        rdir = os.path.join(C.DATA_DIR, cid)
        if not os.path.isdir(rdir):
            continue
        poses = {p: info for p in PAGE_POSES if (info := find_pose(rdir, p))}
        if not poses:
            continue
        fb = poses.get("fb") or next(iter(poses.values()))
        chars.append({
            "id": cid,
            "name": names.get(cid, cid),
            "dir": f"../data/{cid}",
            "category": categorize(cid),
            "poses": poses,
            "version": fb["version"],
            "cover": cover_url(cid, fb),
        })
    add_thumbs(chars)

    os.makedirs(C.VIEWER_DIR, exist_ok=True)
    with open(C.MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump({"characters": chars}, f, ensure_ascii=False, separators=(",", ":"))
    cats = Counter(c["category"] for c in chars)
    print(f"NIKKE 条目 {len(chars)} -> {C.MANIFEST_PATH}")
    print("版本分布:", dict(Counter(c["version"] for c in chars)))
    print("分类分布:", dict(cats))
    sync_counts(len(chars), cats)


if __name__ == "__main__":
    main()
