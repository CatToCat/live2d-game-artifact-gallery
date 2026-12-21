"""Spine 资源文件的通用小工具（拉取、解包、清单生成共用）。"""
import os


def nonempty(path):
    return os.path.isfile(path) and os.path.getsize(path) > 0


def atlas_pages(text):
    """返回 atlas 文本里引用的 .png 贴图页（按出现顺序去重）。"""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "ignore")
    pages = []
    for line in text.splitlines():
        line = line.strip().lstrip("\ufeff")
        if line.endswith(".png") and line not in pages:
            pages.append(line)
    return pages


def read_atlas_pages(path):
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return atlas_pages(f.read())
    except OSError:
        return []
