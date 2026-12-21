"""从拼接 .r 中按容器路径取出单个 UnityFS 段，解密后另存为标准 bundle。

用法：python extract_part.py <容器路径正则> --out <dir> [--index ...]
同一路径同时在基座和增量中时取增量。输出文件名为 <bundle>_<段序号>.bundle。
"""
import argparse
import json
import re
import sys
from pathlib import Path

import UnityPy

import config as C
from extract_assets import configure

UNITYFS = re.compile(rb"UnityFS\x00")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pattern", help="匹配容器路径的正则")
    parser.add_argument("--game", type=Path, default=C.GAME_ROOT)
    parser.add_argument("--index", type=Path, default=C.DATA_DIR / "bundle_index.jsonl")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not args.game:
        sys.exit("需要 --game 或环境变量 AZUR_PROMILIA_GAME")
    configure()
    rx = re.compile(args.pattern, re.I)

    targets = {}
    for line in args.index.open(encoding="utf-8"):
        record = json.loads(line)
        if "error" in record or not any(rx.search(p) for p in record["container"]):
            continue
        key = record["bundle"] if record["scope"] == "incr" else None
        path = C.bundle_dirs(args.game, record["package"])[record["scope"]] / record["bundle"]
        for container in record["container"]:
            if rx.search(container):
                if record["scope"] == "incr" or container not in targets:
                    targets[container] = path
    by_file = {}
    for container, path in targets.items():
        by_file.setdefault(path, set()).add(container)

    args.out.mkdir(parents=True, exist_ok=True)
    for path, wanted in by_file.items():
        data = path.read_bytes()
        offsets = [m.start() for m in UNITYFS.finditer(data)]
        for index, start in enumerate(offsets):
            end = offsets[index + 1] if index + 1 < len(offsets) else len(data)
            env = UnityPy.load(data[start:end])
            hit = wanted & set(env.container)
            if not hit:
                continue
            target = args.out / f"{path.stem}_{index}.bundle"
            target.write_bytes(env.file.save(packer="lz4"))
            print(f"[OK] {target.name}: {', '.join(sorted(hit))[:160]}")


if __name__ == "__main__":
    main()
