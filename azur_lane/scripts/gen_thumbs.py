"""生成列表卡片用的 WebP 缩略图（查看大图、灯箱、档案页仍读原图）：
  data/paintings/<name>.png    -> data/thumbs/paintings/<name>.webp     缩到 600x750 以内（约 1.6 MB -> 60 KB）
  data/shipyardicon/<name>.png -> data/thumbs/shipyardicon/<name>.webp  尺寸不变，只转格式（约 96 KB -> 21 KB）
增量：缩略图比原图新则跳过；原图已删除的缩略图会被清理。
用法: python gen_thumbs.py [paintings|icons ...] [--force]   不传类型则全部处理
"""
import os, sys
import concurrent.futures as cf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C

# 类型 -> (原图目录, 缩略图目录, 最大尺寸（None 表示不缩放）, WebP 质量)
TARGETS = {
    "paintings": (C.PAINTINGS_DIR, C.PAINT_THUMBS_DIR, (600, 750), 80),   # 卡片 4:5，按 2x 高分屏留余量
    "icons": (C.ICONS_DIR, C.ICON_THUMBS_DIR, None, 85),
}


def _one(src, dst, size, quality, force):
    if not force and os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(src):
        return "skip"
    from PIL import Image
    with Image.open(src) as im:
        im = im.convert("RGBA") if im.mode not in ("RGB", "RGBA") else im
        if size:
            im.thumbnail(size, Image.Resampling.LANCZOS, reducing_gap=3.0)
        tmp = dst + ".tmp"
        im.save(tmp, "WEBP", quality=quality, method=4)
    os.replace(tmp, dst)
    return "ok"


def _generate(label, src_dir, dst_dir, size, quality, force, workers):
    if not os.path.isdir(src_dir):
        print(f"缩略图[{label}] 跳过: 没有 {src_dir}")
        return
    os.makedirs(dst_dir, exist_ok=True)
    names = sorted(f[:-4] for f in os.listdir(src_dir) if f.endswith(".png"))
    stats = {}
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(_one, os.path.join(src_dir, n + ".png"), os.path.join(dst_dir, n + ".webp"),
                          size, quality, force): n for n in names}
        for i, fut in enumerate(cf.as_completed(futs), 1):
            try:
                key = fut.result()
            except Exception as e:
                key = "err"
                print(f"  [x] {futs[fut]}: {type(e).__name__} {e}", flush=True)
            stats[key] = stats.get(key, 0) + 1
            if stats.get("ok") and (i % 500 == 0 or i == len(names)):
                print(f"  {i}/{len(names)} " + " ".join(f"{k}={v}" for k, v in sorted(stats.items())), flush=True)
    keep = set(names)
    removed = 0
    for f in os.listdir(dst_dir):
        # .tmp 是中断留下的半成品
        if f.endswith(".tmp") or (f.endswith(".webp") and f[:-5] not in keep):
            os.remove(os.path.join(dst_dir, f))
            removed += 1
    print(f"缩略图[{label}] {len(names)} 张（新生成 {stats.get('ok', 0)}，失败 {stats.get('err', 0)}，清理 {removed}）")


def generate(kinds=None, force=False, workers=8):
    for label in kinds or TARGETS:
        _generate(label, *TARGETS[label], force, workers)


if __name__ == "__main__":
    kinds = [a for a in sys.argv[1:] if not a.startswith("--")]
    unknown = set(kinds) - set(TARGETS)
    if unknown:
        sys.exit(f"未知类型: {', '.join(sorted(unknown))}（可选 {', '.join(TARGETS)}）")
    generate(kinds or None, force="--force" in sys.argv)
