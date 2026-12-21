"""生成角色图鉴数据：viewer/handbook.json（列表）+ viewer/handbook/<group>.json（台词）。

数据来源（均为本地文件，先跑 fetch_handbook_meta.py / fetch_handbook_assets.py）：
  cache/cfg_lua/*.lua         CN 配置表（顺序/名称/稀有度/阵营/舰种/皮肤/台词/语音键）
  data/paintings/*.png        立绘（静态展示）
  data/models/<painting>/     Live2D 模型
  data/shipyardicon/*.png     图鉴卡片头像
  data/voice/<voice_key>/*    解出的语音（文件存在才挂到台词上）

台词 -> 语音 / 动作 的对应规则复刻客户端 ShipWordHelper.GetWordAndCV：
  - 文本：取皮肤自己的 ship_skin_words，缺该项时回落到默认皮（标记 fallback）
  - 语音包：ship_skin_words.voice_key；0/-2 = 用默认皮的包，-1 = 无语音
  - cue 名：character_voice.resource_key；换装有专属台词且 voice_key==0 时加 _<group_index>
  - 好感度追加台词(ship_skin_words_extra)：cue 追加 _ex<阈值>；main_extra 接在主界面句之后编号
  - L2D 动作：character_voice.l2d_action（前端再检查模型是否真有该动作）
"""
import os, sys, json, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
import lua_table

VOICE_URL = "../data/voice"
# 客户端 ShipWordHelper.CVBattleKey / CVGiftKey：这些 cue 在 -battle.b / -gift.b 包里
BATTLE_CUES = {"hp", "link1", "link2", "link3", "link4", "link5", "link6", "link7",
               "skill", "lose", "warcry", "mvp"}
GIFT_CUES = {"gift_prefer", "present_like"}
# 图鉴不展示的台词项（客户端 GetCVList 过滤 unlock_condition[1] < 0；profile 保留作「自我介绍」）
HIDDEN_KEYS = {"link1", "link2", "link3", "link4", "link5", "link6", "link7"}
NATION_NAME = {0: "其他", 1: "白鹰", 2: "皇家", 3: "重樱", 4: "铁血", 5: "东煌", 6: "撒丁帝国",
               7: "北方联合", 8: "自由鸢尾", 9: "维希教廷", 10: "鸢尾教国", 11: "郁金王国",
               12: "晶环联盟", 96: "飓风", 97: "META", 98: "其他"}


def _lua(name, table):
    path = os.path.join(C.CFG_LUA_DIR, name)
    if not os.path.exists(path):
        raise SystemExit(f"缺少 {path}，先运行 fetch_handbook_meta.py")
    return lua_table.parse_file(path, table)


class Tables:
    def __init__(self):
        self.group = _lua("ship_data_group.lua", "ship_data_group")
        self.stat = _lua("ship_data_statistics.lua", "ship_data_statistics")
        self.by_type = _lua("ship_data_by_type.lua", "ship_data_by_type")
        self.skin = _lua("ship_skin_template.lua", "ship_skin_template")
        self.words = _lua("ship_skin_words.lua", "ship_skin_words")
        self.extra = _lua("ship_skin_words_extra.lua", "ship_skin_words_extra")
        self.cv = _lua("character_voice.lua", "character_voice")
        self.actor = _lua("voice_actor_cn.lua", "voice_actor_CN")
        self.namecode = {k: v.get("name", "") for k, v in _lua("name_code.lua", "name_code").items()}
        self.skins_by_group = {}
        for s in self.skin.values():
            if s.get("ship_group") and s.get("painting"):
                self.skins_by_group.setdefault(s["ship_group"], []).append(s)

    def nc(self, text):
        """替换 {namecode:N} 占位为角色名；去掉富文本 <color> 标签。"""
        if not isinstance(text, str):
            return ""
        text = re.sub(r"\{namecode:(\d+)\}", lambda m: self.namecode.get(int(m.group(1)), ""), text)
        return re.sub(r"</?color[^>]*>", "", text)

    def default_stat(self, gid):
        # ShipGroup.getDefaultShipConfig：取该组 1~4 星中第一个存在的
        for k in (1, 2, 3, 4):
            if gid * 10 + k in self.stat:
                return self.stat[gid * 10 + k]
        return None

    def handbook_groups(self):
        """图鉴里显示的舰船组，按 (分类, index_id) 排序 —— 与游戏图鉴顺序一致。"""
        out = []
        for g in self.group.values():
            if not isinstance(g, dict) or g.get("hide"):
                continue
            gid = g.get("group_type")
            if gid and self.default_stat(gid) and self.skins_by_group.get(gid):
                out.append(g)
        out.sort(key=lambda g: (g.get("handbook_type", 0), g.get("index_id", 0)))
        return out

    def skins_of(self, gid):
        # 默认皮在前，其余按皮肤 id（= 换装编号）
        return sorted(self.skins_by_group.get(gid, []), key=lambda s: (s.get("skin_type") != -1, s["id"]))

    def voice_key(self, sid, gid):
        """返回 (语音包号 or None, 该皮肤是否有专属台词表)。"""
        own = self.words.get(sid)
        base = self.words.get(gid * 10) or {}
        w = own or base
        vk = w.get("voice_key", 0) if w else 0
        if vk in (0, -2):
            vk = base.get("voice_key", 0)
            if vk in (0, -2):
                vk = gid
        return (None if vk == -1 else vk), own is not None


def voice_keys_needed(t=None):
    """图鉴里所有皮肤会用到的语音包号（供 fetch_handbook_assets 决定下载哪些 cv 包）。"""
    t = t or Tables()
    keys = set()
    for g in t.handbook_groups():
        gid = g["group_type"]
        for s in t.skins_of(gid):
            vk, _ = t.voice_key(s["id"], gid)
            if vk:
                keys.add(vk)
    return keys


def icons_needed(t=None):
    t = t or Tables()
    return {t.skins_of(g["group_type"])[0]["painting"].lower() for g in t.handbook_groups()}


def _split_main(text):
    return [x for x in text.split("|")] if isinstance(text, str) and text else []


def build_lines(t, gid, skin, available):
    """单个皮肤的台词列表。available(vk) -> 该语音包已解出的 cue 名集合。"""
    sid, gidx = skin["id"], skin.get("group_index", 0)
    own = t.words.get(sid)
    base = t.words.get(gid * 10) or {}
    vk, _ = t.voice_key(sid, gid)
    have = available(vk) if vk else set()
    own_voice = bool(own) and own.get("voice_key", 0) == 0 and gidx != 0

    def audio(cands):
        for c in cands:
            if c in have:
                return f"{VOICE_URL}/{vk}/{c}{C.VOICE_EXT}", c
        return "", ""

    def pick(field):
        """(文本, 是否回落默认皮)"""
        v = (own or {}).get(field)
        if v and v != "nil":
            return v, own is None
        return base.get(field) or "", True

    lines = []
    cvs = sorted((v for v in t.cv.values() if isinstance(v, dict)), key=lambda v: v.get("profile_index", 0))
    main_own, main_fb = pick("main")
    mains = _split_main(main_own)
    for v in cvs:
        key, res = v["key"], v.get("resource_key") or v["key"]
        if key in HIDDEN_KEYS:
            continue
        m = re.fullmatch(r"main(\d+)", key)
        if m:
            i = int(m.group(1))
            text, fb = (mains[i - 1] if len(mains) >= i else ""), main_fb
        else:
            text, fb = pick(key)
        if isinstance(text, list):          # 个别表把字段写成了表，忽略
            text = ""
        cands = ([f"{res}_{gidx}"] if own_voice and not fb else []) + ([res] if fb or not own_voice else [])
        url, cue = audio(cands)
        if not text and not url:
            continue
        lines.append({"k": key, "n": v.get("voice_name") or key, "t": t.nc(text), "a": v.get("l2d_action") or "",
                      "f": url, "c": cue, "fb": bool(fb and gidx)})

    # 好感度追加台词：皮肤自己的 extra 表缺失时回落默认皮
    ex = t.extra.get(sid)
    ex_fb = ex is None
    ex = ex or t.extra.get(gid * 10) or {}
    by_key = {v["key"]: v for v in cvs}
    for field, val in ex.items():
        if not isinstance(val, list) or not val:
            continue
        for thr, text in (x for x in val if isinstance(x, list) and len(x) == 2):
            if field == "main_extra":
                for j, sentence in enumerate(_split_main(text)):
                    n = len(mains) + j + 1
                    res = f"main_{n}"
                    cands = ([f"{res}_{gidx}_ex{thr}"] if own_voice and not ex_fb else []) + [f"{res}_ex{thr}"]
                    url, cue = audio(cands)
                    lines.append({"k": f"main{n}", "n": f"主界面{n}", "t": t.nc(sentence), "a": f"main_{n}",
                                  "f": url, "c": cue, "fb": bool(ex_fb and gidx), "ex": thr})
                continue
            cv = by_key.get(field)
            if not cv:
                continue
            res = cv.get("resource_key") or field
            cands = ([f"{res}_{gidx}_ex{thr}"] if own_voice and not ex_fb else []) + [f"{res}_ex{thr}"]
            url, cue = audio(cands)
            lines.append({"k": field, "n": cv.get("voice_name") or field, "t": t.nc(text),
                          "a": cv.get("l2d_action") or "", "f": url, "c": cue, "fb": bool(ex_fb and gidx), "ex": thr})
    return lines, vk


def _best_painting(p, paintings):
    for suf in ("_n_rw", "_rw", "_n", ""):
        if f"{p}{suf}" in paintings:
            return f"../data/paintings/{p}{suf}.png"
    return ""


def _thumb(img, src_dir="paintings"):
    """列表卡片用缩略图（gen_thumbs.py 生成）；没有就用原图。"""
    prefix = f"../data/{src_dir}/"
    thumbs = C.PAINT_THUMBS_DIR if src_dir == "paintings" else C.ICON_THUMBS_DIR
    name = img[len(prefix):-len(".png")]
    if img.startswith(prefix) and os.path.exists(os.path.join(thumbs, name + ".webp")):
        return f"../data/thumbs/{src_dir}/{name}.webp"
    return img


def _listdir(d):
    return os.listdir(d) if os.path.isdir(d) else []


def generate():
    t = Tables()
    paintings = {f[:-4] for f in _listdir(C.PAINTINGS_DIR) if f.endswith(".png")}
    models = {d for d in _listdir(C.MODELS_DIR) if os.path.exists(os.path.join(C.MODELS_DIR, d, f"{d}.model3.json"))}
    icons = {f[:-4] for f in _listdir(C.ICONS_DIR) if f.endswith(".png")}
    cue_cache = {}

    def available(vk):
        if vk not in cue_cache:
            cue_cache[vk] = {f[:-len(C.VOICE_EXT)] for f in _listdir(os.path.join(C.VOICE_DIR, str(vk)))
                             if f.endswith(C.VOICE_EXT)}
        return cue_cache[vk]

    os.makedirs(C.HANDBOOK_LINES_DIR, exist_ok=True)
    keep = set()
    chars = []
    n_lines = n_audio = 0
    for g in t.handbook_groups():
        gid = g["group_type"]
        st = t.default_stat(gid)
        typ = st.get("type", 0)
        bt = t.by_type.get(typ, {})
        sk = t.skins_of(gid)
        icon_key = sk[0]["painting"].lower()
        nat = st.get("nationality", 0)
        c = {"g": gid, "code": g.get("code", 0), "hb": g.get("handbook_type", 0),
             "name": t.nc(st.get("name", "")), "en": st.get("english_name", ""),
             "rarity": st.get("rarity", 0), "type": bt.get("type_name", ""), "typeId": typ,
             "team": bt.get("team_type", ""), "nation": nat,
             "nationName": NATION_NAME.get(nat, "联动" if nat >= 100 else "其他"),
             "special": "special" in (st.get("tag_list") or []),
             "icon": _thumb(f"../data/shipyardicon/{icon_key}.png", "shipyardicon") if icon_key in icons else "",
             "skins": []}
        skin_lines, voiced = {}, False
        cv_actor = ""
        for s in sk:
            p = s["painting"].lower()
            name = t.nc(s.get("name", "")) if s.get("skin_type") != -1 else c["name"]
            c["skins"].append({"id": s["id"], "name": name, "img": _best_painting(p, paintings),
                               "l2d": f"../data/models/{p}/{p}.model3.json" if p in models else ""})
            lines, vk = build_lines(t, gid, s, available)
            if lines:
                skin_lines[s["id"]] = lines
                n_lines += len(lines)
                k = sum(1 for x in lines if x["f"])
                n_audio += k
                voiced = voiced or k > 0
            if not cv_actor:
                a = t.actor.get(s.get("voice_actor"))
                cv_actor = a.get("actor_name", "") if a else ""
        if not c["icon"]:
            c["icon"] = next((_thumb(x["img"]) for x in c["skins"] if x["img"]), "")
        c["voiced"] = voiced
        c["cv"] = cv_actor
        if skin_lines:
            c["lines"] = f"handbook/{gid}.json"
            keep.add(f"{gid}.json")
            _dump(os.path.join(C.HANDBOOK_LINES_DIR, f"{gid}.json"), {"skins": skin_lines})
        chars.append(c)

    for f in _listdir(C.HANDBOOK_LINES_DIR):        # 清理已不存在的角色
        if f.endswith(".json") and f not in keep:
            os.remove(os.path.join(C.HANDBOOK_LINES_DIR, f))
    _dump(C.HANDBOOK_PATH, {"chars": chars})
    by_hb = {}
    for c in chars:
        by_hb[c["hb"]] = by_hb.get(c["hb"], 0) + 1
    print(f"图鉴 {len(chars)} 角色 (角色/联动/方案/META = {by_hb.get(0,0)}/{by_hb.get(1,0)}/{by_hb.get(2,0)}/{by_hb.get(3,0)})")
    print(f"  有语音 {sum(c['voiced'] for c in chars)}, 台词 {n_lines} 条, 其中带音频 {n_audio}")
    print(f"  有 Live2D {sum(any(s['l2d'] for s in c['skins']) for c in chars)}, "
          f"缺头像 {sum(1 for c in chars if not c['icon'])}")
    print(f"-> {C.HANDBOOK_PATH} ({os.path.getsize(C.HANDBOOK_PATH)/1024:.0f} KB)")
    return chars


def _dump(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


if __name__ == "__main__":
    generate()
