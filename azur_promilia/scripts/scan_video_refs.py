"""从 Timeline 的 CriManaClip 中取出视频路径与时长，并按时长匹配到已解密的视频。

default_package 的 .r 往往由多个 UnityFS 首尾拼接（YooAsset 合包），需要逐段加载。
输出 data/video_refs.json，并给 data/video_manifest.json 中可唯一匹配的条目写入 movie_path。
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import UnityPy

import config as C
from extract_assets import configure

UNITYFS = re.compile(rb"UnityFS\x00")


def scan(path):
    configure()
    data = path.read_bytes()
    found = []
    offsets = [m.start() for m in UNITYFS.finditer(data)] or [0]
    for index, start in enumerate(offsets):
        end = offsets[index + 1] if index + 1 < len(offsets) else len(data)
        try:
            env = UnityPy.load(data[start:end])
        except Exception:
            continue
        container = next(iter(env.container), "")
        for obj in env.objects:
            if obj.type.name != "MonoBehaviour":
                continue
            try:
                tree = obj.read_typetree()
            except Exception:
                continue
            movie = tree.get("m_moviePath")
            if movie:
                found.append({"movie_path": movie.replace("\\", "/"),
                              "duration": round(float(tree.get("m_clipDuration") or 0), 3),
                              "fps": tree.get("m_movieFrameRate"),
                              "timeline": container, "bundle": path.name})
    return found


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", type=Path, default=C.GAME_ROOT)
    parser.add_argument("--index", type=Path, default=C.DATA_DIR / "bundle_index.jsonl")
    parser.add_argument("--filter", default=r"(?i)\.playable$|timeline",
                        help="只扫描容器路径匹配此正则的包")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if not args.game:
        sys.exit("需要 --game 或环境变量 AZUR_PROMILIA_GAME")

    rx = re.compile(args.filter)
    jobs = {}
    for line in args.index.open(encoding="utf-8"):
        record = json.loads(line)
        if record["package"] != "default_package" or "error" in record:
            continue
        if any(rx.search(p) for p in record["container"]):
            # 增量覆盖基座
            if record["scope"] == "incr" or record["bundle"] not in jobs:
                jobs[record["bundle"]] = C.bundle_dirs(args.game)[record["scope"]] / record["bundle"]
    print(f"扫描 {len(jobs)} 个包", flush=True)

    refs = []
    failed = 0
    with ProcessPoolExecutor(args.workers) as pool:
        futures = [pool.submit(scan, p) for p in jobs.values()]
        for done, future in enumerate(as_completed(futures), 1):
            try:
                refs.extend(future.result())
            except Exception as exc:  # 单个包失败（如内存不足）不影响其余结果
                failed += 1
                print(f"[失败] {exc}", flush=True)
            if done % 200 == 0:
                print(f"{done}/{len(futures)}", flush=True)
    if failed:
        print(f"{failed} 个包扫描失败")

    by_path = {}
    for ref in refs:
        entry = by_path.setdefault(ref["movie_path"], {"movie_path": ref["movie_path"],
                                                       "duration": ref["duration"], "timelines": []})
        if ref["timeline"] not in entry["timelines"]:
            entry["timelines"].append(ref["timeline"])
    (C.DATA_DIR / "video_refs.json").write_text(
        json.dumps(sorted(by_path.values(), key=lambda e: e["movie_path"]), ensure_ascii=False, indent=1),
        encoding="utf-8")

    manifest_path = C.DATA_DIR / "video_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    # Timeline 记录的时长和实际帧数时长通常相差不到一帧；只接受双向唯一的匹配
    videos_by_duration = defaultdict(list)
    for video in manifest["videos"]:
        if "duration" in video:
            videos_by_duration[round(video["duration"], 1)].append(video)
    paths_by_duration = defaultdict(list)
    for entry in by_path.values():
        paths_by_duration[round(entry["duration"], 1)].append(entry)
    matched = 0
    for video in manifest["videos"]:
        video.pop("movie_path", None)
        video.pop("timelines", None)
    for key, entries in paths_by_duration.items():
        videos = videos_by_duration.get(key, [])
        if len(entries) == 1 and len(videos) == 1:
            videos[0]["movie_path"] = entries[0]["movie_path"]
            videos[0]["timelines"] = entries[0]["timelines"][:5]
            matched += 1
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"共 {len(by_path)} 个视频路径，按时长唯一匹配 {matched} 个")


if __name__ == "__main__":
    main()
