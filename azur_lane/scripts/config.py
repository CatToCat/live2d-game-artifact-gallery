"""项目路径与配置中心。所有脚本从这里取路径，改结构只需改这里。"""
import os

# 项目根 = 本文件的上级目录
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 目录结构
DATA_DIR       = os.path.join(ROOT, "data")
MODELS_DIR     = os.path.join(DATA_DIR, "models")        # Live2D 模型还原产物
PAINTINGS_DIR  = os.path.join(DATA_DIR, "paintings")     # 立绘 PNG
# 列表卡片用 WebP 缩略图（gen_thumbs.py 生成；大图/灯箱/档案页仍读原图）
PAINT_THUMBS_DIR = os.path.join(DATA_DIR, "thumbs", "paintings")
ICON_THUMBS_DIR  = os.path.join(DATA_DIR, "thumbs", "shipyardicon")
CACHE_DIR      = os.path.join(ROOT, "cache", "AssetBundles")  # 下载的原始 bundle
CONFIG_DIR     = os.path.join(ROOT, "config")
HASHES_DIR     = os.path.join(CONFIG_DIR, "hashes")      # 版本清单 CSV
CFG_JSON_DIR   = os.path.join(CONFIG_DIR, "cfg_json")    # 角色配置(分组/排序用)
VIEWER_DIR     = os.path.join(ROOT, "viewer")
MANIFEST_PATH  = os.path.join(VIEWER_DIR, "manifest.json")

# 角色图鉴
ICONS_DIR      = os.path.join(DATA_DIR, "shipyardicon")  # 图鉴卡片头像 PNG
VOICE_DIR      = os.path.join(DATA_DIR, "voice")         # 语音 <voice_key>/<cue>.webm
CFG_LUA_DIR    = os.path.join(ROOT, "cache", "cfg_lua")  # 图鉴用 CN 配置表原文(Lua)
HANDBOOK_PATH  = os.path.join(VIEWER_DIR, "handbook.json")       # 图鉴列表
HANDBOOK_LINES_DIR = os.path.join(VIEWER_DIR, "handbook")        # 每角色台词 <group>.json
L2D_TOUCH_DIR  = os.path.join(VIEWER_DIR, "l2d_touch")      # 每模型动作语音/触摸规则 <painting>.json
TOOLS_DIR      = os.path.join(ROOT, "tools")             # 外部工具(vgmstream)，自动下载

# 各类 bundle 子目录
PAINTING_BUNDLE = os.path.join(CACHE_DIR, "painting")
LIVE2D_BUNDLE   = os.path.join(CACHE_DIR, "live2d")

# EN 服 CDN / 网关（bilibili CN 服见 README）
CDN  = "https://blhxusstatic.yo-star.com/android"
GATE = ("blhxusgate.yo-star.com", 80)
USER_AGENT = "AzurLaneAssetBot/1.0"

# 代理（海外 CDN；在 GitHub Actions 等海外环境可关掉）
USE_PROXY  = True
PROXY_HTTP = "http://127.0.0.1:7897"
PROXY_SOCKS = ("127.0.0.1", 7897)

# 要处理的资源类型（版本 hashname -> 本地清单名）
WANT_TYPES = {"paintinghash": "PAINTING", "l2dhash": "L2D"}
# 只拉清单、按需挑文件下载的类型（不参与 update.py 的整包增量下载）
#   AZL: 杂项总清单，角色图鉴从中取 shipyardicon/<painting>
#   CV : 语音清单，角色图鉴从中取 cue/cv-<voice_key>[-battle|-gift].b
AUX_TYPES = {"azhash": "AZL", "cvhash": "CV"}

UNITY_FALLBACK_VERSION = "2022.3.51f1"

# ---- 社区元数据（皮肤分组/名称/发布次序）----
# CDN 上的资源名不含"哪个角色哪个皮肤"，靠这份配置表补充。
# 官方 sharecfgdata/ship_skin_template 是蛮啾自定义二进制容器（非 Unity/非压缩/
# 非单字节异或，字段名亦被编码），自行解析需逆向 il2cpp，故复用社区已 dump 的成果。
# 按顺序尝试，第一个通过完整性校验的即采用。
SKIN_TPL_NAME = "ship_skin_template.json"
SKIN_TPL_SOURCES = [
    # 主源：JSON，直接可用
    ("Fernando2603/raw", "json",
     "https://raw.githubusercontent.com/Fernando2603/AzurLaneData/main/sharecfgdata/ship_skin_template.json"),
    # 备源1：同一文件的 jsDelivr 镜像（换 host，raw 被墙时仍可达）
    ("Fernando2603/jsdelivr", "json",
     "https://cdn.jsdelivr.net/gh/Fernando2603/AzurLaneData@main/sharecfgdata/ship_skin_template.json"),
    # 备源2：AzurLaneTools 的 Lua 原始脚本（更新更勤，需转换）
    ("AzurLaneTools/lua", "lua",
     "https://raw.githubusercontent.com/AzurLaneTools/AzurLaneLuaScripts/main/EN/sharecfgdata/ship_skin_template.lua"),
]
# 完整性下限：带 painting 字段的条目数低于此值视为残缺文件，拒绝写入。
# （上游 sharecfg/ 下存在 148KB 残缺版，解析出 0 条 painting，必须挡掉）
SKIN_TPL_MIN_ENTRIES = 2000

# ---- 角色图鉴（CN 简中配置表，AzurLaneTools/AzurLaneLuaScripts）----
# 图鉴需要中文名/稀有度/阵营/舰种/台词文本/语音键，均取 CN 服 Lua 脚本原文。
# 每个文件按顺序尝试多个镜像；文件名 -> (仓库内相对路径, 表名)
HANDBOOK_LUA_MIRRORS = [
    "https://raw.githubusercontent.com/AzurLaneTools/AzurLaneLuaScripts/main/CN/",
    "https://cdn.jsdelivr.net/gh/AzurLaneTools/AzurLaneLuaScripts@main/CN/",
]
HANDBOOK_LUA_FILES = {
    "ship_data_group.lua":       "sharecfg/ship_data_group.lua",        # 图鉴顺序/分类(handbook_type)
    "ship_data_statistics.lua":  "sharecfgdata/ship_data_statistics.lua",  # 名称/稀有度/阵营/舰种
    "ship_data_by_type.lua":     "sharecfg/ship_data_by_type.lua",      # 舰种名/前后排
    "ship_skin_template.lua":    "sharecfgdata/ship_skin_template.lua",  # 皮肤名/顺序/painting
    "ship_skin_words.lua":       "sharecfgdata/ship_skin_words.lua",    # 台词文本 + voice_key
    "ship_skin_words_extra.lua": "sharecfg/ship_skin_words_extra.lua",  # 好感度追加台词(_ex)
    "character_voice.lua":       "sharecfg/character_voice.lua",        # 台词项 -> 音频 cue / L2D 动作
    "voice_actor_cn.lua":        "sharecfg/voice_actor_cn.lua",         # CV 名
    "name_code.lua":             "sharecfg/name_code.lua",              # {namecode:N} 占位名
    "ship_l2d.lua":              "sharecfg/ship_l2d.lua",               # L2D 触摸/拖拽规则(分步交互)
}
# 完整性下限：解析出的条目数低于此值视为残缺，拒绝替换本地缓存
HANDBOOK_LUA_MIN = {"ship_data_group.lua": 800, "ship_data_statistics.lua": 3000,
                    "ship_skin_template.lua": 2500, "ship_skin_words.lua": 2400,
                    "character_voice.lua": 60, "ship_l2d.lua": 3000}

# 语音解码：vgmstream-cli（内置碧蓝航线 HCA 密钥），按平台从 GitHub Release 下载到 TOOLS_DIR
VGMSTREAM_RELEASE = "r2168"
VGMSTREAM_ASSETS = {"win32": "vgmstream-win64.zip", "linux": "vgmstream-linux.zip",
                    "darwin": "vgmstream-mac.zip"}
# 语音转码（ffmpeg）：Opus 单声道 32 kbps，人声足够清晰，全量约 2 GB
VOICE_EXT = ".webm"
VOICE_FFMPEG_ARGS = ["-c:a", "libopus", "-b:a", "32k", "-ac", "1"]
