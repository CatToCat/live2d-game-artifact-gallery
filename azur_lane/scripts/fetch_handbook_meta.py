"""拉取角色图鉴所需的 CN 配置表(Lua 原文) -> cache/cfg_lua/。

为什么用 CN 的 Lua 脚本：图鉴要展示简中名称/台词，且需要 voice_key、
character_voice(台词项 -> 音频 cue / L2D 动作) 等字段；社区 JSON 只有 EN 文本。
AzurLaneTools/AzurLaneLuaScripts 是客户端 Lua 的直接导出，字段最全。

设计与 fetch_metadata.py 一致：
  - 每个文件按 config.HANDBOOK_LUA_MIRRORS 顺序尝试，任一通过校验即停
  - 完整性校验：解析出的条目数 >= HANDBOOK_LUA_MIN（挡住残缺/错误页面）
  - 原子写入；全部镜像失败时保留旧文件，只告警

用法:
  python fetch_handbook_meta.py           # 拉取全部
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
import lua_table
import requests

# 文件名 -> 表名（用于校验条目数）
TABLE_OF = {
    "ship_data_group.lua": "ship_data_group",
    "ship_data_statistics.lua": "ship_data_statistics",
    "ship_data_by_type.lua": "ship_data_by_type",
    "ship_skin_template.lua": "ship_skin_template",
    "ship_skin_words.lua": "ship_skin_words",
    "ship_skin_words_extra.lua": "ship_skin_words_extra",
    "character_voice.lua": "character_voice",
    "voice_actor_cn.lua": "voice_actor_CN",
    "name_code.lua": "name_code",
    "ship_l2d.lua": "ship_l2d",
}


def _proxies():
    return {"http": C.PROXY_HTTP, "https": C.PROXY_HTTP} if C.USE_PROXY else None


def _count(text, name):
    return len(lua_table.parse_table(text, TABLE_OF[name]))


def _write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def fetch_one(name, rel):
    dst = os.path.join(C.CFG_LUA_DIR, name)
    need = C.HANDBOOK_LUA_MIN.get(name, 1)
    for base in C.HANDBOOK_LUA_MIRRORS:
        url = base + rel
        try:
            r = requests.get(url, proxies=_proxies(), timeout=120, headers={"user-agent": C.USER_AGENT})
            r.raise_for_status()
            r.encoding = "utf-8"
            n = _count(r.text, name)
            if n < need:
                print(f"  [x] {name} @ {url.split('/')[2]}: 仅 {n} 条(<{need})，疑似残缺", flush=True)
                continue
            _write_atomic(dst, r.text)
            print(f"  [OK] {name}: {n} 条", flush=True)
            return True
        except Exception as e:
            print(f"  [x] {name} @ {url.split('/')[2]}: {type(e).__name__} {e}", flush=True)
    if os.path.exists(dst):
        print(f"  ! {name} 所有镜像失败，沿用本地缓存", flush=True)
        return True
    print(f"  !! {name} 所有镜像失败且无本地缓存", flush=True)
    return False


def fetch():
    """返回是否全部可用（新拉取或本地已有）。"""
    ok = True
    for name, rel in C.HANDBOOK_LUA_FILES.items():
        ok = fetch_one(name, rel) and ok
    return ok


if __name__ == "__main__":
    sys.exit(0 if fetch() else 1)
