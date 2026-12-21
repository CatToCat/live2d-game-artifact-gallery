"""把指定 UnityFS 包解密为标准（无 UnityCN）bundle，供 AssetStudio 等外部工具读取。

只读客户端；输出写到 --out 目录，文件名与原包相同。
"""
import argparse
import sys
from pathlib import Path

import UnityPy

import config as C
from extract_assets import configure


def find_bundle(game, name):
    for package in ("default_package", "raw_base_package", "static_package"):
        dirs = C.bundle_dirs(game, package)
        for scope in ("incr", "base"):  # 增量优先
            path = dirs[scope] / name
            if path.exists():
                return path
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bundles", nargs="+", help="包文件名（xxx.r）")
    parser.add_argument("--game", type=Path, default=C.GAME_ROOT)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not args.game:
        sys.exit("需要 --game 或环境变量 AZUR_PROMILIA_GAME")
    configure()
    args.out.mkdir(parents=True, exist_ok=True)
    for name in args.bundles:
        src = find_bundle(args.game, name)
        if not src:
            print(f"[跳过] 找不到 {name}")
            continue
        env = UnityPy.load(str(src))
        bundle = env.file
        # UnityPy 写回时不重新加密；用 lz4 压缩以保持体积可控
        data = bundle.save(packer="lz4")
        (args.out / name).write_bytes(data)
        print(f"[OK] {src.parent.parent.name}/{name} -> {len(data) // 1024} KB")


if __name__ == "__main__":
    main()
