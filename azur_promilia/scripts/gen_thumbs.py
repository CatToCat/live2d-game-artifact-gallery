"""生成画廊卡片用的 WebP 缩略图：data/paintings/<image> -> data/thumbs/paintings/<image>.webp。

卡片只显示几百像素，原图最大约 5 MB；查看大图仍读原图。缩略图路径写入清单条目的 thumb 字段，
缺失或读取失败时画廊回落原图。extract_assets.py 每次运行后自动调用；也可单独运行：
    python azur_promilia/scripts/gen_thumbs.py [--force]
"""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

import config as C

SIZE = (600, 750)                 # 卡片 4:5，按 2x 高分屏留余量
QUALITY = 82
THUMB_ROOT = "thumbs/paintings"   # 相对 data/；Spine 封面在 thumbs/<角色>/ 下，互不干扰


def _make(src, dst, force):
    if not force and dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return False
    with Image.open(src) as image:
        image = image.convert("RGBA") if image.mode not in ("RGB", "RGBA") else image
        image.thumbnail(SIZE, Image.Resampling.LANCZOS, reducing_gap=3.0)
        dst.parent.mkdir(parents=True, exist_ok=True)
        temp = dst.with_suffix(".tmp")
        image.save(temp, "WEBP", quality=QUALITY, method=4)
    temp.replace(dst)
    return True


def add_thumbs(items, data_dir=C.DATA_DIR, force=False, workers=8):
    """为每个条目生成缩略图并写入 item["thumb"]（相对 data/），返回新生成的数量。"""
    def run(item):
        item.pop("thumb", None)
        src = data_dir / "paintings" / item["image"]
        rel = f"{THUMB_ROOT}/{Path(item['image']).with_suffix('.webp').as_posix()}"
        if not src.is_file():
            return 0
        try:
            made = _make(src, data_dir / rel, force)
        except Exception as exc:
            print(f"  缩略图失败 {item['image']}: {exc}", file=sys.stderr)
            return 0
        item["thumb"] = rel
        return int(made)

    with ThreadPoolExecutor(workers) as pool:
        made = sum(pool.map(run, items))
    # 清理不再对应任何条目的缩略图和中断留下的 .tmp
    root = data_dir / THUMB_ROOT
    keep = {(data_dir / item["thumb"]).resolve() for item in items if "thumb" in item}
    if root.is_dir():
        for path in root.rglob("*"):
            if path.is_file() and path.resolve() not in keep:
                path.unlink()
    return made


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="重建全部缩略图")
    args = parser.parse_args(argv)
    manifest_path = C.DATA_DIR / "manifest.json"
    if not manifest_path.is_file():
        parser.error("找不到 data/manifest.json，请先运行 extract_assets.py")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    made = add_thumbs(manifest["items"], force=args.force)
    temp = manifest_path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(manifest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temp.replace(manifest_path)
    print(f"缩略图：{sum('thumb' in x for x in manifest['items'])}/{len(manifest['items'])} 张可用，新生成 {made} 张")


if __name__ == "__main__":
    main()
