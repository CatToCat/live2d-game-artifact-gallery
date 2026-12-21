"""生成查看器清单 viewer/nikke_manifest.json，并把数量同步到 index.html / README.md。

扫描 data/<id>/，每个目录识别四种姿态（目录里实际有 .skel + .atlas 即算）：
    fb       : <id>/             立绘全身（活动 / 剧情场景也放这里）
    cover    : <id>/cover/       半身（掩体）
    aim      : <id>/aim/         瞄准
    skillcut : <id>/skillcut/    技能演出（仅本地解包才有）
每套读取 skel 头部识别 Spine 版本（4.0 / 4.1），前端据此选择运行时。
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


def sync_counts(n_total, n_chars):
    """把实际数量回写到 index.html 与 README.md。"""
    repo = os.path.dirname(C.BASE)
    rules = {
        "index.html": [
            (r'(<span class="tag">Spine · )\d+(</span>)', rf"\g<1>{n_total}\g<2>"),
            (r'(<span class="tag">角色 · )\d+(</span>)', rf"\g<1>{n_chars}\g<2>"),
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

    os.makedirs(C.VIEWER_DIR, exist_ok=True)
    with open(C.MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump({"characters": chars}, f, ensure_ascii=False, separators=(",", ":"))
    cats = Counter(c["category"] for c in chars)
    print(f"NIKKE 条目 {len(chars)} -> {C.MANIFEST_PATH}")
    print("版本分布:", dict(Counter(c["version"] for c in chars)))
    print("分类分布:", dict(cats))
    sync_counts(len(chars), cats.get("character", 0))


if __name__ == "__main__":
    main()
