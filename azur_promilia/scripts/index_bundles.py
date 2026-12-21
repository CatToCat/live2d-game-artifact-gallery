"""为本地 UnityFS 包建立容器路径与对象类型索引（只读）。

输出 JSON Lines：每个包一行，包含 package/scope/bundle/size/mtime、
容器路径列表与对象类型计数。用于后续按路径定位资源。
"""
import argparse
import json
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import UnityPy

import config as C
from extract_assets import configure

PACKAGES = ("default_package", "raw_streaming_package", "raw_nostreaming_package",
            "raw_base_package", "static_package")
UNITYFS = re.compile(rb"UnityFS\x00")


def index_one(path):
    configure()
    stat = path.stat()
    record = {"bundle": path.name, "size": stat.st_size, "mtime": int(stat.st_mtime)}
    try:
        data = path.read_bytes()
        if not data.startswith(b"UnityFS"):
            record["error"] = f"not UnityFS ({data[:7]!r})"
            return record
        # YooAsset 会把多个 UnityFS 首尾拼接进一个 .r，需要逐段加载
        offsets = [m.start() for m in UNITYFS.finditer(data)]
        types, container, failed = Counter(), [], 0
        for index, start in enumerate(offsets):
            end = offsets[index + 1] if index + 1 < len(offsets) else len(data)
            try:
                env = UnityPy.load(data[start:end])
            except Exception:
                failed += 1
                continue
            types.update(obj.type.name for obj in env.objects)
            container.extend(env.container.keys())
        record["parts"] = len(offsets)
        if failed:
            record["failed_parts"] = failed
        record["types"] = dict(types)
        record["container"] = sorted(set(container))
    except Exception as exc:  # 记录后继续，不中断全量扫描
        record["error"] = f"{type(exc).__name__}: {exc}"[:300]
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", type=Path, default=C.GAME_ROOT)
    parser.add_argument("--scope", choices=("base", "incr", "both"), default="both")
    parser.add_argument("--packages", nargs="+", default=list(PACKAGES))
    parser.add_argument("--out", type=Path, default=C.DATA_DIR / "bundle_index.jsonl")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if not args.game:
        sys.exit("需要 --game 或环境变量 AZUR_PROMILIA_GAME")

    jobs = []
    scopes = ("base", "incr") if args.scope == "both" else (args.scope,)
    for package in args.packages:
        dirs = C.bundle_dirs(args.game, package)
        for scope in scopes:
            if dirs[scope].is_dir():
                files = sorted(p for p in dirs[scope].iterdir() if p.is_file())
                jobs.extend((package, scope, p) for p in files[:args.limit])

    args.out.parent.mkdir(parents=True, exist_ok=True)
    done = 0
    with ProcessPoolExecutor(args.workers) as pool, open(args.out, "w", encoding="utf-8") as out:
        futures = {pool.submit(index_one, p): (pkg, scope) for pkg, scope, p in jobs}
        for future in as_completed(futures):
            pkg, scope = futures[future]
            out.write(json.dumps({"package": pkg, "scope": scope, **future.result()},
                                 ensure_ascii=False) + "\n")
            done += 1
            if done % 1000 == 0:
                print(f"{done}/{len(jobs)}", flush=True)
    print(f"完成 {done} 个文件 -> {args.out}")


if __name__ == "__main__":
    main()
