"""生成 Live2D 动作语音 / 分步触摸数据：viewer/l2d_touch/<model>.json（每个模型一份）。

数据来源：
  cache/AssetBundles/live2d/<model>   AnimationClip 事件（OnCommonTrigger / OnFinishAnim）
  cache/cfg_lua/ship_l2d.lua          触摸/拖拽规则（皮肤 ship_skin_template.ship_l2d_id）
  viewer/manifest.json                模型 -> 皮肤 id
  图鉴台词（gen_handbook.build_lines） 动作 -> 台词语音（主界面/触摸等，character_voice.l2d_action）

复刻客户端 Live2DPainting：
  - 动作内语音：事件 OnCommonTrigger，data = "vocal_<N>"，播放 CV 包里的 vocal_<N>_<group_index>
    （interaction_/bgm/bgmsingle/bgmvolume 是皮肤音效与 BGM，本地没有对应 cue 包，只保留事件）
  - 动作结束：OnFinishAnim 的时间点（还原的 motion3 都是 Loop，前端据此回到 idle）
  - 分步交互：规则原样精简后输出，由前端按 Live2dDrag 的逻辑执行

输出字段：
  voice  {动作: [[秒, url 或 "", cue], ...]}   url 为空 = CV 包里缺这个 cue
  se     {动作: [[秒, 事件串], ...]}           未复现的音效/BGM 事件
  end    {动作: 秒}
  lines  {动作: [{f, t, n}]}                   台词语音（同一动作可能有多句）
  rules  [...]                                 ship_l2d 规则（无规则的皮肤为空）
"""
import os, sys, json, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
import lua_table

L2D_BUNDLES = os.path.join(C.CACHE_DIR, "live2d")
EVENT_CACHE = os.path.join(C.ROOT, "cache", "l2d_events.json")
VOICE_URL = "../data/voice"
RULE_DROP = {"ship_skin_id"}


def _sig(path):
    st = os.stat(path)
    return f"{st.st_size}-{int(st.st_mtime)}"


def _clip_events(bundle):
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = C.UNITY_FALLBACK_VERSION
    env = UnityPy.load(bundle)
    out = {}
    for o in env.objects:
        if o.type.name != "AnimationClip":
            continue
        d = o.read_typetree()
        ev = [[round(e["time"], 3), e["functionName"], e.get("data") or ""]
              for e in d.get("m_Events", []) if e["functionName"] in ("OnCommonTrigger", "OnFinishAnim")]
        if ev:
            out[d["m_Name"]] = ev
    return out


def load_events(names):
    """{model: {clip: [[t, fn, data], ...]}}；按 bundle 大小+修改时间增量缓存。"""
    cache = {}
    if os.path.exists(EVENT_CACHE):
        with open(EVENT_CACHE, encoding="utf-8") as f:
            cache = json.load(f)
    dirty = 0
    for n in names:
        b = os.path.join(L2D_BUNDLES, n)
        if not os.path.exists(b):
            continue
        sig = _sig(b)
        if cache.get(n, {}).get("sig") == sig:
            continue
        try:
            cache[n] = {"sig": sig, "ev": _clip_events(b)}
            dirty += 1
        except Exception as e:
            print(f"  [x] {n}: {type(e).__name__} {e}", flush=True)
    if dirty:
        os.makedirs(os.path.dirname(EVENT_CACHE), exist_ok=True)
        with open(EVENT_CACHE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(cache, f, separators=(",", ":"))
        os.replace(EVENT_CACHE + ".tmp", EVENT_CACHE)
    return {n: v["ev"] for n, v in cache.items()}, dirty


def _compact(v):
    if v in ("", 0, None) or v == [] or v == {}:
        return None
    return v


def compact_rule(r):
    return {k: v for k, v in r.items() if k not in RULE_DROP and _compact(v) is not None}


def generate():
    import gen_handbook as H
    t = H.Tables()
    l2d = lua_table.parse_file(os.path.join(C.CFG_LUA_DIR, "ship_l2d.lua"), "ship_l2d") \
        if os.path.exists(os.path.join(C.CFG_LUA_DIR, "ship_l2d.lua")) else {}
    with open(os.path.join(C.VIEWER_DIR, "manifest.json"), encoding="utf-8") as f:
        models = json.load(f)["models"]
    events, dirty = load_events([m["name"] for m in models])

    cue_cache = {}

    def available(vk):
        if vk not in cue_cache:
            d = os.path.join(C.VOICE_DIR, str(vk))
            cue_cache[vk] = {x[:-len(C.VOICE_EXT)] for x in (os.listdir(d) if os.path.isdir(d) else [])
                             if x.endswith(C.VOICE_EXT)}
        return cue_cache[vk]

    os.makedirs(C.L2D_TOUCH_DIR, exist_ok=True)
    keep, n_rules, n_voice, missing = set(), 0, 0, []
    for m in models:
        name, sid = m["name"], m.get("id")
        skin = t.skin.get(sid) if isinstance(sid, int) else None
        out = {"voice": {}, "se": {}, "end": {}, "lines": {}, "rules": []}
        vk = gidx = None
        if skin:
            gid, gidx = skin.get("ship_group"), skin.get("group_index", 0)
            vk, _ = t.voice_key(sid, gid)
            lines, _ = H.build_lines(t, gid, skin, available)
            for l in sorted(lines, key=lambda l: bool(l.get("ex"))):
                if l["a"] and l["f"]:
                    out["lines"].setdefault(l["a"], []).append({"f": l["f"], "t": l["t"], "n": l["n"]})
            ids = skin.get("ship_l2d_id") or []
            out["rules"] = [compact_rule(l2d[i]) for i in ids if i in l2d]
            n_rules += len(out["rules"])
        have = available(vk) if vk else set()
        for clip, evs in (events.get(name) or {}).items():
            for tm, fn, data in evs:
                if fn == "OnFinishAnim":
                    out["end"][clip] = max(out["end"].get(clip, 0), tm)
                    continue
                mo = re.fullmatch(r"vocal_(\d+)", data)
                if mo and gidx is not None:
                    cue = f"vocal_{mo.group(1)}_{gidx}"
                    url = f"{VOICE_URL}/{vk}/{cue}{C.VOICE_EXT}" if cue in have else ""
                    out["voice"].setdefault(clip, []).append([tm, url, cue])
                    n_voice += 1
                    if not url:
                        missing.append(f"{name}:{cue}")
                else:
                    out["se"].setdefault(clip, []).append([tm, data])
        fn = f"{name}.json"
        keep.add(fn)
        H._dump(os.path.join(C.L2D_TOUCH_DIR, fn), out)

    for f in os.listdir(C.L2D_TOUCH_DIR):
        if f.endswith(".json") and f not in keep:
            os.remove(os.path.join(C.L2D_TOUCH_DIR, f))
    with_rules = sum(1 for m in models if os.path.exists(os.path.join(C.L2D_TOUCH_DIR, m["name"] + ".json")))
    print(f"L2D 动作数据 {len(keep)} 个模型（新解析事件 {dirty}），触摸规则 {n_rules} 条，动作内语音 {n_voice} 处")
    if missing:
        print(f"  CV 包中缺失的动作语音 {len(missing)} 处: {', '.join(missing)}")
    return with_rules


if __name__ == "__main__":
    generate()
