"""解密 raw_nostreaming_package 中的 Lua 字节码（XOR 0x40 + 128 字节头），可选用 unluac 反编译。

输出：<out>/luac/<bundle>.luac 与 <out>/lua/<推断路径>.lua；索引写到 <out>/lua_index.json。
"""
import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import config as C

PACKAGE = "raw_nostreaming_package"
LUA_SIG = b"\x1bLua"
XOR_KEY = 0x40


def decode(raw):
    data = bytes(b ^ XOR_KEY for b in raw)
    start = data.find(LUA_SIG)
    return data[start:] if start >= 0 else None


def chunk_name(luac):
    # Lua 5.3 头 (33 字节) 之后：upvalue 数 1 字节，接着 source 字符串（长度 1 字节，0xFF 时为 size_t）
    pos = 34
    size = luac[pos]
    pos += 1
    if size == 0xFF:
        size = int.from_bytes(luac[pos:pos + 8], "little")
        pos += 8
    if size == 0:
        return None
    return luac[pos:pos + size - 1].decode("utf-8", "replace").lstrip("@=")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game", type=Path, default=C.GAME_ROOT)
    parser.add_argument("--out", type=Path, default=C.DATA_DIR / "lua")
    parser.add_argument("--unluac", type=Path, help="unluac.jar 路径；省略则只导出 .luac")
    parser.add_argument("--java", default="java")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if not args.game:
        sys.exit("需要 --game 或环境变量 AZUR_PROMILIA_GAME")

    dirs = C.bundle_dirs(args.game, PACKAGE)
    files = {}
    for scope in ("base", "incr"):  # 增量覆盖基座
        if dirs[scope].is_dir():
            for path in dirs[scope].glob("*.r"):
                files[path.name] = (scope, path)

    luac_dir = args.out / "luac"
    lua_dir = args.out / "lua"
    luac_dir.mkdir(parents=True, exist_ok=True)
    index, skipped = [], 0
    for name, (scope, path) in sorted(files.items()):
        luac = decode(path.read_bytes())
        if not luac:
            skipped += 1
            continue
        target = luac_dir / (path.stem + ".luac")
        target.write_bytes(luac)
        source = chunk_name(luac) or path.stem
        rel = re.sub(r"[^\w./-]", "_", source.replace("\\", "/")).lstrip("./")
        if not rel.endswith(".lua"):
            rel += ".lua"
        index.append({"bundle": name, "scope": scope, "source": source, "lua": rel})

    print(f"解出 {len(index)} 个 luac，跳过 {skipped} 个非 Lua 文件")

    if args.unluac:
        def run(entry):
            out = lua_dir / entry["lua"]
            out.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run([args.java, "-jar", str(args.unluac),
                                     str(luac_dir / (Path(entry["bundle"]).stem + ".luac"))],
                                    capture_output=True)
            if result.returncode == 0:
                out.write_bytes(result.stdout)
            else:
                entry["error"] = result.stderr.decode("utf-8", "replace")[:200]
        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(run, index))
        print(f"反编译失败 {sum('error' in e for e in index)} 个")

    (args.out / "lua_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
