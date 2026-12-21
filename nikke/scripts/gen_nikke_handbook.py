"""生成 NIKKE 角色图鉴数据 nikke/viewer/nikke_handbook.json。

元数据来源：社区 API https://nikke-api.pages.dev/api/nikkes
    (职业 / 代码 / 武器 / 企业 / 爆裂阶段 / 稀有度 / 时装 / 卡面图)
映射规则：resourceId -> 本地 data 目录 c%03d；时装 skinIndex -> c%03d_%02d。
只保留本地 manifest 里存在 Spine 资源的条目。

用法：
    python gen_nikke_handbook.py              # 在线拉取
    python gen_nikke_handbook.py nikkes.json  # 使用本地缓存的 API 响应
"""
import json
import os
import sys

import requests

from config import MANIFEST_PATH, PROXY, VIEWER_DIR

API_URL = "https://nikke-api.pages.dev/api/nikkes"
OUT_PATH = os.path.join(VIEWER_DIR, "nikke_handbook.json")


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


def burst_info(cut, local, sid, rid):
    """爆裂演出的图层合成信息（背景 / 人物 / 前景特效按同一时间轴叠加播放）。

    API 里的 playback.layers 描述了游戏内的合成方式；骨骼文件用本地 skillcut。
    皮肤没有自己的 skillcut 时沿用本体的。
    """
    if not cut or not cut.get("playback"):
        return None
    for owner in (sid, rid):
        sc = local.get(owner, {}).get("poses", {}).get("skillcut")
        if sc:
            pb = cut["playback"]
            return {
                "dir": local[owner]["dir"],
                "sub": sc.get("sub", ""),
                "skel": sc["skel"],
                "atlas": sc["atlas"],
                "mode": pb.get("mode", "single"),
                "duration": pb.get("duration"),
                "layers": [
                    {k: l[k] for k in ("role", "animation", "transform") if k in l}
                    for l in pb.get("layers", [])
                ],
            }
    return None


def main():
    api = load_api(sys.argv[1] if len(sys.argv) > 1 else None)
    with open(MANIFEST_PATH, encoding="utf-8") as f:
        local = {c["id"]: c for c in json.load(f)["characters"]}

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
            "burst": burst_info(c.get("burstCutscene"), local, rid, rid),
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
                "burst": burst_info(k.get("burstCutscene"), local, sid, rid),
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
    print(f"wrote {len(out)} nikke / {sum(len(x['skins']) for x in out)} skins -> {OUT_PATH}")


if __name__ == "__main__":
    main()
