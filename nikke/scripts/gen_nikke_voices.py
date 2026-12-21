"""生成 NIKKE 角色语音数据 nikke/viewer/voices/<cXXX>.json（按角色拆分，详情页按需加载）。

来源：社区 API https://nikke-api.pages.dev/api/nikkes/<resourceId>
    details.voices[]：每条含 costumeIndex(时装) / categoryGroup(场景分组) / 字幕 / ko·ja·en 音频
    details.cv：声优
原始响应缓存到 nikke/data/_api/<cXXX>.json，重复运行不会重新请求（--refresh 强制刷新）。

用法：
    python gen_nikke_voices.py              # 全部角色
    python gen_nikke_voices.py c103 c170    # 指定角色
    python gen_nikke_voices.py --refresh
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import requests

from config import DATA_DIR, PROXY, VIEWER_DIR

API_URL = "https://nikke-api.pages.dev/api/nikkes/{}"
HANDBOOK_PATH = os.path.join(VIEWER_DIR, "nikke_handbook.json")
OUT_DIR = os.path.join(VIEWER_DIR, "voices")
CACHE_DIR = os.path.join(DATA_DIR, "_api")
LANGS = ("ja", "ko", "en")


def fetch(rid, refresh):
    cache = os.path.join(CACHE_DIR, rid + ".json")
    if not refresh and os.path.exists(cache):
        with open(cache, encoding="utf-8") as f:
            return json.load(f)
    proxies = {"http": PROXY, "https": PROXY} if PROXY else None
    last = None
    for _ in range(4):
        try:
            r = requests.get(API_URL.format(int(rid[1:])), timeout=60, proxies=proxies)
            r.raise_for_status()
            break
        except requests.RequestException as e:
            last = e
    else:
        raise last
    data = r.json()
    with open(cache, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return data


def text_of(t):
    t = t or {}
    return (t.get("zh-TW") or t.get("en") or t.get("ja") or t.get("ko") or "").strip()


def convert(data):
    det = data.get("details") or {}
    lines = []
    for v in sorted(det.get("voices") or [], key=lambda v: (v.get("costumeIndex", 0), v.get("order", 0))):
        audio = {k: v["voice"][k] for k in LANGS if (v.get("voice") or {}).get(k)}
        if not audio:
            continue
        lines.append({
            "skin": v.get("costumeIndex", 0),
            "group": v.get("categoryGroup", 0),
            "key": v.get("speechId", ""),
            "label": text_of(v.get("label")),
            "text": text_of(v.get("text")),
            "love": v.get("conditionAttractiveLevel", 1) > 1,
            "audio": audio,
        })
    cv = det.get("cv") or {}
    return {
        "cv": {k: cv[k].replace("CV :", "").strip() for k in LANGS if cv.get(k)},
        "lines": lines,
    }


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    refresh = "--refresh" in sys.argv
    with open(HANDBOOK_PATH, encoding="utf-8") as f:
        ids = [c["id"] for c in json.load(f)["characters"]]
    if args:
        ids = [i for i in ids if i in args]
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(CACHE_DIR, exist_ok=True)

    def job(rid):
        try:
            out = convert(fetch(rid, refresh))
        except Exception as e:  # noqa: BLE001
            return rid, f"ERR {e}"
        with open(os.path.join(OUT_DIR, rid + ".json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        return rid, len(out["lines"])

    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(job, ids))
    bad = [r for r in res if isinstance(r[1], str)]
    total = sum(r[1] for r in res if not isinstance(r[1], str))
    print(f"wrote {len(res) - len(bad)} characters / {total} lines -> {OUT_DIR}")
    for rid, err in bad:
        print(" ", rid, err)


if __name__ == "__main__":
    main()
