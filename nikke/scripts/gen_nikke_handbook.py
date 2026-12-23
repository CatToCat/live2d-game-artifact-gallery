"""生成 NIKKE 角色图鉴数据 nikke/viewer/nikke_handbook.json。

元数据来源：社区 API https://nikke-api.pages.dev/api/nikkes
    (职业 / 代码 / 武器 / 企业 / 爆裂阶段 / 稀有度 / 时装 / 卡面图 / 爆裂演出图层)
映射规则：resourceId -> 本地 data 目录 c%03d；时装 skinIndex -> c%03d_%02d。
只保留本地 manifest 里存在 Spine 资源的条目。
爆裂演出按 skillcut id 精确匹配本地文件，缺失的从 API 给的 CDN 下载到 data/_burst/；
仍然没有资源的皮肤写入 nikke/MISSING_BURST.md。

用法：
    python gen_nikke_handbook.py              # 在线拉取
    python gen_nikke_handbook.py nikkes.json  # 使用本地缓存的 API 响应
"""
import json
import os
import re
import sys

import requests

from config import DATA_DIR, MANIFEST_PATH, PROXY, VIEWER_DIR

API_URL = "https://nikke-api.pages.dev/api/nikkes"
OUT_PATH = os.path.join(VIEWER_DIR, "nikke_handbook.json")
MISSING_PATH = os.path.join(os.path.dirname(VIEWER_DIR), "MISSING_BURST.md")


def load_api(src):
    if src:
        with open(src, encoding="utf-8") as f:
            return json.load(f)
    proxies = {"http": PROXY, "https": PROXY} if PROXY else None
    r = requests.get(API_URL, timeout=60, proxies=proxies)
    r.raise_for_status()
    return r.json()


def pick_name(n):
    return n.get("zh-TW") or n.get("en") or n.get("ko") or ""


def download_cut(cut):
    """本地没有的 skillcut 从 API 给的 CDN 地址下载到 data/_burst/<cut id>/（已存在则跳过）。"""
    cid = cut["id"]
    folder = os.path.join(DATA_DIR, "_burst", cid)
    skel = cut["skeleton"].rsplit("/", 1)[-1]
    atlas = cut["atlas"].rsplit("/", 1)[-1]
    files = [(cut["skeleton"], skel), (cut["atlas"], atlas)] + [
        (t["url"], t["name"]) for t in cut.get("textures") or []
    ]
    os.makedirs(folder, exist_ok=True)
    proxies = {"http": PROXY, "https": PROXY} if PROXY else None
    for url, name in files:
        path = os.path.join(folder, name)
        if os.path.exists(path) and os.path.getsize(path) > 0:
            continue
        for attempt in range(4):
            try:
                r = requests.get(url, timeout=120, proxies=proxies)
                r.raise_for_status()
                break
            except requests.RequestException:
                if attempt == 3:
                    raise
        with open(path + ".part", "wb") as f:
            f.write(r.content)
        os.replace(path + ".part", path)
    return {"dir": "../data/_burst/" + cid, "sub": "", "skel": skel, "atlas": atlas}


def find_cut(cut, local, sid, rid):
    """按 skillcut id 精确找本地文件：皮肤/本体的 skillcut 姿态 → 同名独立目录 → 下载。"""
    cid = cut["id"]
    for owner in (sid, rid):
        sc = local.get(owner, {}).get("poses", {}).get("skillcut")
        if sc and sc["skel"][:-5] == cid:
            return {"dir": local[owner]["dir"], "sub": sc.get("sub", ""), "skel": sc["skel"], "atlas": sc["atlas"]}
    own = local.get(cid.lower(), {}).get("poses", {}).get("fb")
    if own and own["skel"][:-5] == cid:
        return {"dir": local[cid.lower()]["dir"], "sub": own.get("sub", ""), "skel": own["skel"], "atlas": own["atlas"]}
    return download_cut(cut)


def burst_info(cut, local, sid, rid, missing):
    """爆裂演出的图层合成信息（背景 / 人物 / 前景特效按同一时间轴叠加播放）。

    API 里的 playback.layers 描述了游戏内的合成方式；骨骼文件优先用本地，缺失则下载。
    """
    if not cut or not cut.get("playback"):
        return None
    try:
        files = find_cut(cut, local, sid, rid)
    except Exception as e:  # noqa: BLE001
        missing.append(f"{sid} {cut['id']} 下载失败: {e}")
        return None
    pb = cut["playback"]
    return {
        **files,
        "mode": pb.get("mode", "single"),
        "duration": pb.get("duration"),
        "layers": [
            {k: l[k] for k in ("role", "animation", "transform") if k in l}
            for l in pb.get("layers", [])
        ],
    }


def main():
    api = load_api(sys.argv[1] if len(sys.argv) > 1 else None)
    with open(MANIFEST_PATH, encoding="utf-8") as f:
        local = {c["id"]: c for c in json.load(f)["characters"]}
    missing = []

    out = []
    for c in api["characters"]:
        rid = "c%03d" % c["resourceId"]
        if rid not in local:
            continue
        skins = [{
            "id": rid,
            "name": "基础时装",
            "card": c["images"].get("medium"),
            "poses": list(local[rid]["poses"]),
            "burst": burst_info(c.get("burstCutscene"), local, rid, rid, missing),
        }]
        for k in sorted(c.get("costumes") or [], key=lambda k: k["skinIndex"]):
            sid = "%s_%02d" % (rid, k["skinIndex"])
            if sid not in local:
                continue
            skins.append({
                "id": sid,
                "name": pick_name(k.get("name") or {}),
                "card": (k.get("images") or {}).get("medium"),
                "desc": ((k.get("description") or {}).get("zh-TW") or "").replace("\n", " "),
                "poses": list(local[sid]["poses"]),
                "burst": burst_info(k.get("burstCutscene"), local, sid, rid, missing),
            })
        out.append({
            "id": rid,
            "uid": c["id"],
            "name": pick_name(c["name"]),
            "en": c["name"].get("en", ""),
            "rarity": c["rarity"],
            "class": c["class"],
            "burst": c["burst"],
            "corp": c["corporation"],
            "element": c["element"],
            "weapon": (c.get("weapon") or {}).get("type"),
            "card": c["images"].get("medium"),
            "icon": c["images"].get("icon"),
            "skins": skins,
        })

    os.makedirs(VIEWER_DIR, exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump({"characters": out}, f, ensure_ascii=False, separators=(",", ":"))
    index_path = os.path.join(os.path.dirname(os.path.dirname(VIEWER_DIR)), "index.html")
    try:
        with open(index_path, encoding="utf-8") as f:
            src = f.read()
        pattern = r'(<span class="tag" id="nikke-handbook-count">角色图鉴 · )\d+(</span>)'
        updated = re.sub(pattern, rf"\g<1>{len(out)}\g<2>", src)
        if updated != src:
            with open(index_path, "w", encoding="utf-8", newline="") as f:
                f.write(updated)
    except OSError as e:
        print(f"  首页角色图鉴计数同步跳过: {e}")
    print(f"wrote {len(out)} nikke / {sum(len(x['skins']) for x in out)} skins -> {OUT_PATH}")
    no_cut = [(x, s) for x in out for s in x["skins"] if not s["burst"]]
    print(f"burst: {sum(len(x['skins']) for x in out) - len(no_cut)} ok, {len(no_cut)} without cutscene -> {MISSING_PATH}")
    for m in missing:
        print("  ", m)
    write_missing(no_cut, missing)


def write_missing(no_cut, failed):
    lines = [
        "# NIKKE 图鉴：缺少爆裂演出的角色",
        "",
        "由 `nikke/scripts/gen_nikke_handbook.py` 自动生成，请勿手改。",
        "",
        "以下皮肤在社区 API（nikke-api.pages.dev）、ArtHub 清单、Nikke-db CDN 中都没有 skillcut 资源，",
        "图鉴里「爆裂」按钮显示为禁用。社区补档后重新运行脚本即可自动补上。",
        "",
        f"共 {len(no_cut)} 项。",
        "",
        "| 皮肤 id | 角色 | 稀有度 | 企业 | 爆裂阶段 |",
        "|---|---|---|---|---|",
    ]
    for c, s in no_cut:
        lines.append(f"| `{s['id']}` | {c['name']} / {c['en']} | {c['rarity']} | {c['corp']} | {c['burst']} |")
    if failed:
        lines += ["", "## 下载失败（API 有记录但文件拉取失败，重跑脚本会重试）", ""]
        lines += [f"- {m}" for m in failed]
    with open(MISSING_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
