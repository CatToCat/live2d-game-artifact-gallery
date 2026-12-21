"""从 Nikke-db CDN 拉取 NIKKE 立绘 / 模型（Spine）资源。

要拉取的角色 = l2d.json 索引里的全部条目 + data/ 下已有但索引没收录的 cNNN[_NN] 目录
（索引不全，例如 c515 未收录，但 CDN 上资源实际存在）。

每个角色尝试三种姿态，本地已完整（skel + atlas + 全部贴图页）的姿态直接跳过：
    fb   : {id}/{stem}.skel|.atlas        stem = 索引里的 f 字段，默认 {id}_00
    cover: {id}/cover/{id}_cover_00.skel|.atlas
    aim  : {id}/aim/{id}_aim_00.skel|.atlas
另外下载渲染好的头像 si_{id}_00_s.png 存为 _icon.png（列表封面）。

用法：
    python fetch_nikke.py             # 拉全部（增量）
    python fetch_nikke.py c010 c470   # 只拉指定 id
    python fetch_nikke.py --limit 20  # 只拉前 20 个（快速验证）
"""
import os
import re
import json
import time
import argparse
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

import config as C
from common import nonempty, atlas_pages, read_atlas_pages

# Cloudflare Pages（nikke-db-legacy.pages.dev）会对缺少 UA / Referer 的请求返回 403；
# 对不存在的文件则返回 200 + HTML，需要按 content-type 甄别。
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Referer": "https://nikke-db-legacy.pages.dev/",
}
CHAR_DIR_RE = re.compile(r"^c\d{3}(_\d{2})?$")

_local = threading.local()


def session():
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        s.headers.update(HEADERS)
        if C.PROXY:
            s.proxies.update({"http": C.PROXY, "https": C.PROXY})
        _local.session = s
    return s


def get(url, timeout=60, want_image=False):
    """GET 一个文件，返回内容；不存在（非 200 / 返回 HTML）返回 None，网络错误重试 3 次。"""
    for attempt in range(3):
        try:
            r = session().get(url, timeout=timeout)
        except requests.RequestException:
            time.sleep(0.5 * (attempt + 1))
            continue
        ctype = r.headers.get("content-type", "")
        if r.status_code != 200 or not r.content or ctype.startswith("text/html"):
            return None
        if want_image and not ctype.startswith("image"):
            return None
        return r.content
    return None


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def fetch_index():
    for url in C.INDEX_URLS:
        data = get(url, timeout=30)
        if not data:
            continue
        try:
            index = json.loads(data)
        except ValueError:
            continue
        if isinstance(index, list) and len(index) > 50:
            with open(C.INDEX_CACHE, "w", encoding="utf-8") as f:
                json.dump(index, f, ensure_ascii=False, indent=2)
            return index
    if os.path.exists(C.INDEX_CACHE):
        print("  [提示] 索引拉取失败，使用本地缓存的 l2d.json")
        with open(C.INDEX_CACHE, encoding="utf-8") as f:
            return json.load(f)
    raise RuntimeError("无法获取 l2d.json 索引")


def pose_files(cid, pose, f_name):
    """返回 (CDN 子路径, 本地目录, skel 名, atlas 名)。"""
    if pose == "fb":
        stem, sub, local_dir = f_name or f"{cid}_00", "", os.path.join(C.DATA_DIR, cid)
    else:
        stem, sub, local_dir = f"{cid}_{pose}_00", f"{pose}/", os.path.join(C.DATA_DIR, cid, pose)
    return sub, local_dir, f"{stem}.skel", f"{stem}.atlas"


def pose_complete(local_dir, skel, atlas):
    if not (nonempty(os.path.join(local_dir, skel)) and nonempty(os.path.join(local_dir, atlas))):
        return False
    pages = read_atlas_pages(os.path.join(local_dir, atlas))
    return bool(pages) and all(nonempty(os.path.join(local_dir, p)) for p in pages)


def fetch_pose(cid, pose, f_name):
    """返回 'have'（本地已完整）/ 'new'（本次下载）/ None（CDN 上没有）。"""
    sub, local_dir, skel, atlas = pose_files(cid, pose, f_name)
    if pose_complete(local_dir, skel, atlas):
        return "have"
    # 活动场景可能已由本地解包放在 data/{f 小写}/ 下，不再重复下载
    if pose == "fb" and f_name and pose_complete(os.path.join(C.DATA_DIR, f_name.lower()), skel, atlas):
        return "have"

    base_url = f"{C.CDN_BASE}/{cid}/{sub}"
    atlas_data = get(base_url + atlas, timeout=30)
    pages = atlas_pages(atlas_data) if atlas_data else []
    if not pages:
        return None
    skel_path = os.path.join(local_dir, skel)
    if not nonempty(skel_path):
        skel_data = get(base_url + skel)
        if not skel_data:
            return None
        save(skel_path, skel_data)
    save(os.path.join(local_dir, atlas), atlas_data)
    for png in pages:
        png_path = os.path.join(local_dir, png)
        if not nonempty(png_path):
            data = get(base_url + png)
            if data:
                save(png_path, data)
    return "new"


def fetch_icon(cid):
    dest = os.path.join(C.DATA_DIR, cid, "_icon.png")
    if nonempty(dest):
        return
    data = get(f"{C.SPRITE_BASE}/si_{cid}_00_s.png", timeout=30, want_image=True)
    if data:
        save(dest, data)


def fetch_character(entry):
    cid, f_name = entry["id"], entry.get("f")
    result = {}
    for pose in C.POSES:
        state = fetch_pose(cid, pose, f_name)
        if state:
            result[pose] = state
    if result:
        fetch_icon(cid)
    return result


def build_targets(index):
    """索引条目 + data/ 下索引没收录的角色目录。"""
    targets = list(index)
    known = {e["id"] for e in index}
    if os.path.isdir(C.DATA_DIR):
        for name in sorted(os.listdir(C.DATA_DIR)):
            if name not in known and CHAR_DIR_RE.match(name) and os.path.isdir(os.path.join(C.DATA_DIR, name)):
                targets.append({"id": name})
    return targets


def main():
    ap = argparse.ArgumentParser(description="从 Nikke-db CDN 增量拉取 Spine 资源")
    ap.add_argument("ids", nargs="*", help="只拉取指定角色 id")
    ap.add_argument("--limit", type=int, default=0, help="只拉前 N 个角色")
    args = ap.parse_args()

    os.makedirs(C.DATA_DIR, exist_ok=True)
    print("拉取索引 ...")
    index = fetch_index()
    targets = build_targets(index)
    print(f"索引 {len(index)} 条，加上索引外的已有角色目录共 {len(targets)} 个")
    if args.ids:
        wanted = set(args.ids)
        targets = [e for e in targets if e["id"] in wanted]
    if args.limit:
        targets = targets[: args.limit]

    t0 = time.time()
    n_new = n_none = 0
    with ThreadPoolExecutor(max_workers=C.WORKERS) as ex:
        futs = {ex.submit(fetch_character, e): e["id"] for e in targets}
        for done, fut in enumerate(as_completed(futs), 1):
            cid = futs[fut]
            try:
                result = fut.result()
            except Exception as err:
                print(f"  [{done}/{len(targets)}] {cid:14s} 失败: {err}")
                continue
            if not result:
                n_none += 1
                print(f"  [{done}/{len(targets)}] {cid:14s} CDN 上无资源")
            elif "new" in result.values():
                n_new += 1
                new = ",".join(p for p, s in result.items() if s == "new")
                print(f"  [{done}/{len(targets)}] {cid:14s} 新下载 {new}")

    print(f"\n完成：{len(targets)} 个角色，其中 {n_new} 个有新下载，{n_none} 个 CDN 上无资源，"
          f"用时 {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
