"""下载并还原角色图鉴资源：
  - 图鉴头像   AZL.csv  shipyardicon/<painting>          -> data/shipyardicon/<painting>.png
  - 角色语音   CV.csv   cue/cv-<vk>[-battle|-gift].b      -> data/voice/<vk>/<cue>.webm

语音包是 CRI ADX2 的 ACB（内嵌 AWB，HCA 编码 + 碧蓝航线密钥）。vgmstream-cli 内置该
密钥，可直接按 cue 名解出 wav；再用 ffmpeg 转 Opus（config.VOICE_FFMPEG_ARGS）。

增量：每个语音包目录写 .src.json 记录来源包 md5，未变化则跳过；头像同理(.icons.json)。
原始 .b 包解码后即删除（不进 cache/，省 ~4 GB）。

用法:
  python fetch_handbook_assets.py                 # 头像 + 全部语音
  python fetch_handbook_assets.py --icons         # 只头像
  python fetch_handbook_assets.py --voice 20607 10000   # 只指定语音包
  python fetch_handbook_assets.py --limit 20      # 只处理前 N 个语音包（试跑）
"""
import os, sys, io, json, glob, shutil, subprocess, tempfile, zipfile, re
import concurrent.futures as cf
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C
import requests

sess = requests.Session()
if C.USE_PROXY:
    sess.proxies = {"http": C.PROXY_HTTP, "https": C.PROXY_HTTP}
sess.headers["user-agent"] = C.USER_AGENT
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _rows(label, prev=False):
    base = os.path.join(C.CONFIG_DIR, "hashes_prev") if prev else C.HASHES_DIR
    path = os.path.join(base, f"{label}.csv")
    out = {}
    if not os.path.exists(path):
        return out
    for line in open(path, encoding="utf-8"):
        p = line.strip().split(",")
        if len(p) >= 3 and p[1].isdigit():
            out[p[0]] = (int(p[1]), p[2])
    return out


def _cands(label, prefix=""):
    """path -> [(size, md5), ...]：先当前清单，再上次清单。
    新客户端发版后，未改动的文件随 APK 内置，CDN 上新 md5 会 404，
    但旧 md5 的文件仍可下载 —— 所以要按序回落。"""
    out = {}
    for rows in (_rows(label), _rows(label, prev=True)):
        for p, v in rows.items():
            if p.startswith(prefix) and v not in out.setdefault(p, []):
                out[p].append(v)
    return out


def _get(md5, size=None):
    last = None
    for _ in range(4):
        try:
            r = sess.get(f"{C.CDN}/resource/{md5}", timeout=120)
            if r.status_code == 404:
                raise FileNotFoundError(md5)
            r.raise_for_status()
            if size is not None and len(r.content) != size:
                raise IOError(f"大小不符 {len(r.content)} != {size}")
            return r.content
        except FileNotFoundError:
            raise
        except Exception as e:
            last = e
    raise last


def _get_any(cands):
    """依次尝试 [(size, md5)]，返回 (bytes, md5)。"""
    last = None
    for size, md5 in cands:
        try:
            return _get(md5, size), md5
        except Exception as e:
            last = e
    raise last or FileNotFoundError("无候选")


def _load_json(path):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}


def _save_json(path, obj):
    tmp = path + ".tmp"
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    os.replace(tmp, path)


# ---------------------------------------------------------------- 头像

def fetch_icons(keys):
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = C.UNITY_FALLBACK_VERSION
    rows = {p[len("shipyardicon/"):]: v for p, v in _cands("AZL", "shipyardicon/").items()}
    os.makedirs(C.ICONS_DIR, exist_ok=True)
    state_path = os.path.join(C.ICONS_DIR, ".icons.json")
    state = _load_json(state_path)
    # 已下载且 md5 属于候选之一(当前或上次清单)即视为最新
    todo = [k for k in sorted(keys) if k in rows and
            (state.get(k) not in {m for _, m in rows[k]} or not os.path.exists(os.path.join(C.ICONS_DIR, k + ".png")))]
    missing = len([k for k in keys if k not in rows])
    print(f"  头像: 需要 {len(keys)}，清单缺 {missing}，待下载 {len(todo)}", flush=True)

    def one(k):
        data, md5 = _get_any(rows[k])
        env = UnityPy.load(io.BytesIO(data))
        for o in env.objects:
            if o.type.name == "Texture2D":
                o.read().image.save(os.path.join(C.ICONS_DIR, k + ".png"))
                return k, md5
        raise IOError("bundle 内无 Texture2D")

    ok = err = 0
    with cf.ThreadPoolExecutor(16) as ex:
        futs = {ex.submit(one, k): k for k in todo}
        for fut in cf.as_completed(futs):
            try:
                k, md5 = fut.result()
                state[k] = md5
                ok += 1
            except Exception as e:
                k = futs[fut]
                if os.path.exists(os.path.join(C.ICONS_DIR, k + ".png")):
                    continue                  # 新包暂不可下载时保留旧头像
                err += 1
                print(f"    头像失败 {k}: {type(e).__name__} {e}", flush=True)
    _save_json(state_path, state)
    print(f"  头像完成: ok={ok} err={err}", flush=True)


# ---------------------------------------------------------------- 工具

def ensure_vgmstream():
    exe = "vgmstream-cli.exe" if sys.platform == "win32" else "vgmstream-cli"
    found = shutil.which(exe)
    if found:
        return found
    d = os.path.join(C.TOOLS_DIR, "vgmstream")
    path = os.path.join(d, exe)
    if os.path.exists(path):
        return path
    plat = "win32" if sys.platform == "win32" else ("darwin" if sys.platform == "darwin" else "linux")
    asset = C.VGMSTREAM_ASSETS[plat]
    url = f"https://github.com/vgmstream/vgmstream/releases/download/{C.VGMSTREAM_RELEASE}/{asset}"
    print(f"  下载 vgmstream {C.VGMSTREAM_RELEASE}: {url}", flush=True)
    r = sess.get(url, timeout=300)
    r.raise_for_status()
    os.makedirs(d, exist_ok=True)
    zipfile.ZipFile(io.BytesIO(r.content)).extractall(d)
    if sys.platform != "win32":
        os.chmod(path, 0o755)
    return path


def ensure_ffmpeg():
    f = shutil.which("ffmpeg")
    if not f:
        raise SystemExit("未找到 ffmpeg，请先安装并加入 PATH（语音转码需要）")
    return f


# ---------------------------------------------------------------- 语音

def _packs_for(vk, cv):
    """cv: path -> [(size, md5), ...]（当前清单在前）。"""
    out = {}
    for suf in ("", "-battle", "-gift"):
        p = f"cue/cv-{vk}{suf}.b"
        if p in cv:
            out[p] = cv[p]
    return out


def _decode_pack(vgm, data, work):
    """ACB 字节 -> work/wav/<cue>.wav（主包/战斗包/礼物包解到同一目录）。"""
    acb = os.path.join(work, "pack.acb")
    with open(acb, "wb") as f:
        f.write(data)
    wav_dir = os.path.join(work, "wav")
    os.makedirs(wav_dir, exist_ok=True)
    subprocess.run([vgm, "-S", "0", "-o", os.path.join(wav_dir, "?n.wav"), acb],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    os.remove(acb)


def _encode_all(ffmpeg, wav_dir, out_dir):
    """一个 ffmpeg 进程转一批文件（每个文件启动一次 ffmpeg 太慢）。"""
    wavs = sorted(glob.glob(os.path.join(wav_dir, "*.wav")))
    os.makedirs(out_dir, exist_ok=True)
    done = []
    for i in range(0, len(wavs), 40):
        batch = wavs[i:i + 40]
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
        for w in batch:
            cmd += ["-i", w]
        for j, w in enumerate(batch):
            name = _BAD_CHARS.sub("_", os.path.splitext(os.path.basename(w))[0])
            cmd += ["-map", f"{j}:a", *C.VOICE_FFMPEG_ARGS, "-vn", os.path.join(out_dir, name + C.VOICE_EXT)]
            done.append(name)
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return done


def fetch_voice_one(vk, packs, vgm, ffmpeg):
    out_dir = os.path.join(C.VOICE_DIR, str(vk))
    state_path = os.path.join(out_dir, ".src.json")
    old = _load_json(state_path)
    # 已解出的包 md5 仍在候选里（当前或上次清单）即视为最新
    if old and set(old) == set(packs) and all(old[p] in {m for _, m in packs[p]} for p in packs) \
            and glob.glob(os.path.join(out_dir, "*" + C.VOICE_EXT)):
        return vk, "skip", 0
    work = tempfile.mkdtemp(prefix=f"alcv_{vk}_")
    try:
        want = {}
        for p, cands in packs.items():
            data, want[p] = _get_any(cands)
            _decode_pack(vgm, data, work)
        wav_dir = os.path.join(work, "wav")
        if not glob.glob(os.path.join(wav_dir, "*.wav")):
            return vk, "empty", 0
        # 先转到临时目录，成功后整体替换，避免半成品
        tmp_out = os.path.join(work, "out")
        names = _encode_all(ffmpeg, wav_dir, tmp_out)
        produced = glob.glob(os.path.join(tmp_out, "*" + C.VOICE_EXT))
        if len(produced) < len(names):
            return vk, f"encode {len(produced)}/{len(names)}", len(produced)
        if os.path.isdir(out_dir):
            shutil.rmtree(out_dir)
        shutil.move(tmp_out, out_dir)
        _save_json(state_path, want)
        return vk, "ok", len(produced)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def fetch_voices(keys, workers=6):
    cv = _cands("CV", "cue/cv-")
    if not cv:
        print("  无 CV 清单（config/hashes/CV.csv），跳过语音。先运行 fetch_manifests.py", flush=True)
        return
    vgm, ffmpeg = ensure_vgmstream(), ensure_ffmpeg()
    jobs = [(vk, _packs_for(vk, cv)) for vk in sorted(keys)]
    no_pack = [vk for vk, p in jobs if not p]
    jobs = [(vk, p) for vk, p in jobs if p]
    total_mb = sum(c[0][0] for _, p in jobs for c in p.values()) / 1e6
    print(f"  语音: {len(jobs)} 个语音包（{total_mb:.0f} MB，含已是最新的），无包 {len(no_pack)}", flush=True)
    os.makedirs(C.VOICE_DIR, exist_ok=True)
    stats = {}
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(fetch_voice_one, vk, p, vgm, ffmpeg): vk for vk, p in jobs}
        for i, fut in enumerate(cf.as_completed(futs), 1):
            vk = futs[fut]
            try:
                _, st, n = fut.result()
                key = st.split()[0]
            except Exception as e:
                st, key = f"err {type(e).__name__}: {e}", "err"
            if key not in ("ok", "skip") and os.path.isdir(os.path.join(C.VOICE_DIR, str(vk))):
                key = "kept"                  # 新包暂不可下载时保留旧语音
            stats[key] = stats.get(key, 0) + 1
            if key not in ("ok", "skip"):
                print(f"    cv-{vk}: {st}", flush=True)
            if i % 25 == 0 or i == len(futs):
                print(f"  {i}/{len(futs)} " + " ".join(f"{k}={v}" for k, v in sorted(stats.items())), flush=True)


def fetch(icons=True, voice=True, only_voice=None, limit=None):
    import gen_handbook
    t = gen_handbook.Tables()
    if icons:
        fetch_icons(gen_handbook.icons_needed(t))
    if voice:
        keys = sorted(gen_handbook.voice_keys_needed(t))
        if only_voice:
            keys = [k for k in keys if k in only_voice] or list(only_voice)
        if limit:
            keys = keys[:limit]
        fetch_voices(keys)


if __name__ == "__main__":
    a = sys.argv[1:]
    only = None
    if "--voice" in a:
        i = a.index("--voice")
        only = {int(x) for x in a[i + 1:] if x.isdigit()}
    lim = int(a[a.index("--limit") + 1]) if "--limit" in a else None
    fetch(icons="--voice" not in a, voice="--icons" not in a, only_voice=only, limit=lim)
