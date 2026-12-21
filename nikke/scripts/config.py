"""NIKKE 资源拉取 / 解包 / 清单生成配置。

NIKKE 立绘 = Spine 4.0 / 4.1 骨骼动画（.skel + .atlas + .png）。
"""
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # nikke/
DATA_DIR = os.path.join(BASE, "data")
VIEWER_DIR = os.path.join(BASE, "viewer")
MANIFEST_PATH = os.path.join(VIEWER_DIR, "nikke_manifest.json")
INDEX_CACHE = os.path.join(DATA_DIR, "_l2d_index.json")

# ── 路线 A：社区 Nikke-db 托管的已解包 Spine 资源 ──────────────────────
# 角色索引，按顺序尝试；nikke-db-vue 是社区当前维护的完整索引
INDEX_URLS = (
    "https://raw.githubusercontent.com/Nikke-db/nikke-db-vue/main/src/utils/json/l2d.json",
    "https://cdn.jsdelivr.net/gh/Nikke-db/nikke-db-vue@main/src/utils/json/l2d.json",
    "https://nikke-db-legacy.pages.dev/js/json/l2d.json",
)
CDN_BASE = "https://nikke-db-legacy.pages.dev/l2d"
# 渲染好的头像图标（列表封面用）
SPRITE_BASE = "https://nikke-db-legacy.pages.dev/images/sprite"

# 姿态：full body / cover / aim
POSES = ("fb", "cover", "aim")

# 代理（与 azur_lane 一致）；设为空字符串即直连
PROXY = os.environ.get("NIKKE_PROXY", "http://127.0.0.1:7897")

WORKERS = 12

# ── 路线 B：本地客户端缓存（旧版 naps 格式）─────────────────────────
# 目录结构: <LOCAL_ASSETS>/naps/<hash前2位>/<md5>  (无扩展名)
#   文件头 "UnityFS" = 明文 Unity 包（UnityPy 可直接解）
#   文件头 "NKAB"    = NIKKE 私有加密包（不支持）
LOCAL_ASSETS = os.environ.get("NIKKE_LOCAL_ASSETS", os.path.join(BASE, "raw"))
