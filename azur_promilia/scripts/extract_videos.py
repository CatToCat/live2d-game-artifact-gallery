"""解密 raw_streaming_package 中的 CRI USM 视频并无损封装为 WebM（只读客户端）。

USM 视频流为 VP9，使用 CRI 传统 XOR 加密；本地所有样本共用同一 key。
音频（HCA）若存在只原样导出，不解码。需要 PATH 中有 ffmpeg / ffprobe。
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from wannacri.usm import Usm
from wannacri.usm.media.protocols import OpMode

import config as C

USM_KEY = 0x0047FB45F9E40C93
PACKAGE = "raw_streaming_package"


def is_usm(path):
    with open(path, "rb") as fh:
        return fh.read(4) == b"CRID"


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,r_frame_rate:format=duration",
         "-of", "json", str(path)], capture_output=True, text=True, check=True)
    info = json.loads(out.stdout)
    stream = info["streams"][0]
    num, den = stream["r_frame_rate"].split("/")
    return {"width": stream["width"], "height": stream["height"],
            "fps": round(int(num) / int(den), 3),
            "duration": round(float(info["format"]["duration"]), 3)}


def extract_one(src, scope, out_dir, thumb_dir):
    stem = src.stem
    target = out_dir / f"{stem}.webm"
    record = {"bundle": src.name, "scope": scope, "size": src.stat().st_size,
              "mtime": int(src.stat().st_mtime)}
    try:
        usm = Usm.open(str(src), encoding="shift-jis", key=USM_KEY)
        record["audio_tracks"] = len(usm.audios)
        with tempfile.TemporaryDirectory() as tmp:
            ivf = Path(tmp) / f"{stem}.ivf"
            with open(ivf, "wb") as fh:
                for packet, _ in usm.videos[0].stream(OpMode.DECRYPT, usm.video_key):
                    fh.write(packet)
            # 解密结果正确时 VP9 可完整解码；先校验首帧再封装
            check = subprocess.run(["ffmpeg", "-v", "error", "-i", str(ivf), "-frames:v", "1",
                                    "-f", "null", "-"], capture_output=True, text=True)
            if check.returncode or check.stderr.strip():
                raise RuntimeError(f"decode check failed: {check.stderr[:200]}")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(ivf), "-c", "copy",
                            str(target)], check=True)
        for index, audio in enumerate(usm.audios):
            with open(out_dir / f"{stem}.{index}.hca", "wb") as fh:
                for packet in audio.stream(OpMode.DECRYPT, usm.audio_key):
                    fh.write(packet)
        record.update(probe(target))
        thumb = thumb_dir / f"{stem}.jpg"
        seek = min(2.0, record["duration"] / 2)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(seek), "-i", str(target),
                        "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4", str(thumb)],
                       check=True)
        record["video"] = f"videos/{target.name}"
        record["thumb"] = f"videos/thumbs/{thumb.name}"
        with open(target, "rb") as fh:
            record["sha1"] = hashlib.sha1(fh.read()).hexdigest()
    except Exception as exc:
        target.unlink(missing_ok=True)
        record["error"] = f"{type(exc).__name__}: {exc}"[:300]
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", type=Path, default=C.GAME_ROOT)
    parser.add_argument("--scope", choices=("base", "incr", "both"), default="both")
    parser.add_argument("--bundle", action="append", help="只处理指定文件名，可重复")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--force", action="store_true", help="重新生成已存在的视频")
    args = parser.parse_args()
    if not args.game:
        sys.exit("需要 --game 或环境变量 AZUR_PROMILIA_GAME")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        sys.exit("需要 ffmpeg / ffprobe")

    out_dir = C.DATA_DIR / "videos"
    thumb_dir = out_dir / "thumbs"
    thumb_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = C.DATA_DIR / "video_manifest.json"
    old = {}
    if manifest_path.exists():
        old = {r["bundle"]: r for r in json.loads(manifest_path.read_text(encoding="utf-8"))["videos"]}

    dirs = C.bundle_dirs(args.game, PACKAGE)
    scopes = ("base", "incr") if args.scope == "both" else (args.scope,)
    jobs = []
    for scope in scopes:
        if not dirs[scope].is_dir():
            continue
        for path in sorted(dirs[scope].glob("*.r")):
            if args.bundle and path.name not in args.bundle:
                continue
            if is_usm(path):
                jobs.append((path, scope))
    jobs = jobs[:args.limit]
    print(f"发现 {len(jobs)} 个 USM", flush=True)

    records = dict(old)
    todo = []
    for path, scope in jobs:
        prev = old.get(path.name)
        if (not args.force and prev and "error" not in prev and prev.get("size") == path.stat().st_size
                and (out_dir / f"{path.stem}.webm").exists()):
            continue
        todo.append((path, scope))

    done = 0
    with ProcessPoolExecutor(args.workers) as pool:
        futures = [pool.submit(extract_one, p, s, out_dir, thumb_dir) for p, s in todo]
        for future in as_completed(futures):
            record = future.result()
            records[record["bundle"]] = record
            done += 1
            status = record.get("error") or f"{record['width']}x{record['height']} {record['duration']}s"
            print(f"[{done}/{len(todo)}] {record['bundle']} {status}", flush=True)

    videos = sorted(records.values(), key=lambda r: (r["scope"], r["bundle"]))
    manifest_path.write_text(json.dumps({"key": f"{USM_KEY:016X}", "videos": videos},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
    errors = sum(1 for r in videos if "error" in r)
    print(f"完成：{len(videos)} 条，失败 {errors} -> {manifest_path}")


if __name__ == "__main__":
    main()
