# NIKKE（胜利女神）数据源与工具说明

本文说明 NIKKE 美术资源（Spine 骨骼动画立绘/模型）的**数据来源**、**本地文件位置**、
以及**拆解 → 重组**工具链。所有脚本在 `nikke/scripts/`。

> NIKKE 的立绘/模型是 **Spine 骨骼动画**（`.skel` + `.atlas` + `.png`），**不是 Live2D**。
> 每套资源包含骨骼数据 `.skel`、图集描述 `.atlas`、贴图页 `.png`。

---

## 一、数据源（两条路，互补）

### 路线 A：社区 Nikke-db（常规立绘，主路线）

社区项目 [`Nikke-db`](https://github.com/Nikke-db/Nikke-db.github.io) 已把 Spine 资源
解包并托管在 CDN 上，直接按角色 id 下载即可。

| 用途 | 地址 |
|------|------|
| 角色索引 `l2d.json`（name/id/f，按顺序尝试） | `https://raw.githubusercontent.com/Nikke-db/nikke-db-vue/main/src/utils/json/l2d.json`<br>`https://cdn.jsdelivr.net/gh/Nikke-db/nikke-db-vue@main/src/utils/json/l2d.json`<br>`https://nikke-db-legacy.pages.dev/js/json/l2d.json` |
| Spine 资源根 | `https://nikke-db-legacy.pages.dev/l2d` |
| 渲染好的头像图标（列表封面用） | `https://nikke-db-legacy.pages.dev/images/sprite` |

配置位置：`nikke/scripts/config.py`（代理用环境变量 `NIKKE_PROXY`，设为空即直连）

**资源 URL 规律**（三种姿态）：
```
fb   (立绘全身): {CDN}/l2d/{id}/{stem}.skel | .atlas | .png     stem = 索引的 f 字段，默认 {id}_00
cover(半身):     {CDN}/l2d/{id}/cover/{id}_cover_00.skel | .atlas | .png
aim  (瞄准):     {CDN}/l2d/{id}/aim/{id}_aim_00.skel | .atlas | .png
头像图标:        {CDN}/images/sprite/si_{id}_00_s.png
```
- `.atlas` 是文本文件，里面列出引用的所有 `.png` 页，脚本据此逐个下载贴图。
- Cloudflare Pages（`pages.dev`）会对**缺少 UA / Referer 的请求返回 403**，
  抓取时必须伪装浏览器 UA + 带 `Referer: https://nikke-db-legacy.pages.dev/`。
- 对不存在的文件返回 **200 + HTML**，需按 `content-type` 甄别。
- 索引 `l2d.json` 收录不全（如 c515 未收录，但 CDN 上资源实际存在）。拉取时会把
  `data/` 下已有、索引里没有的 `cNNN[_NN]` 目录一并探测补抓。

### 路线 B：本地游戏客户端缓存（技能演出 / 活动 / 剧情）

游戏客户端把资源以 **content-addressed** 方式缓存在本地，可直接解包，
补充 Nikke-db 没有的技能演出（skillcut）和部分活动、剧情场景。

**旧版缓存格式**（`extract_local.py` 支持的格式）：
```
<NIKKE_LOCAL_ASSETS>/naps/<hash前2位>/<md5>     # 无扩展名，共 256 个桶(00~ff)
```
默认路径 `nikke/raw/`（可用环境变量 `NIKKE_LOCAL_ASSETS` 覆盖），已在 `.gitignore` 里排除。

每个缓存文件头分两种：

| 文件头 | 类型 | 占比 | 是否可解 |
|--------|------|------|----------|
| `UnityFS` | 明文 Unity 包 | 约 76%（25266 个） | ✅ UnityPy 直接解 |
| `NKAB` | NIKKE 私有加密包 | 约 24%（8073 个） | ❌ 暂不支持（见下） |

> **重要**：常规立绘 **fb / cover / aim 几乎都在 NKAB 加密包里**，明文包只有
> skillcut / eventscene / 剧情过场。而本项目缓存的 NKAB 全部是 **v4**，
> **目前没有公开可用的 v4 解密器**，故本地拆不出 fb/cover/aim，需走路线 A 从 CDN 获取。
> 详见 [`NKAB_ENCRYPTION.md`](./NKAB_ENCRYPTION.md)。

> 实测一次全盘扫描：25266 个明文包 → `.skel` 共 588 套（skillcut 434 / eventscene 82 /
> 剧情 70 / fb 仅 2），基本不含 fb/cover/aim。

> **新版客户端格式不同**：现在的客户端把资源放在
> `%USERPROFILE%\AppData\LocalLow\com_gamamobi\<游戏名>\com.shiftup.patch\`
> （PC 版也可能在安装目录 `Unity\com_gamamobi_<游戏名>\` 下），按分类分成
> `core / dp / fd / ja / saus` 等子目录，每个子目录是 `chunk\store.cdb`（几 GB 的大文件）
> + `store.cdb.idx` 索引 + `catalog.ndb` 清单，不再是 `naps/`。`extract_local.py` 目前**不支持**这种格式。

---

## 二、本地文件位置（本项目内）

```
nikke/
├── raw/
│   └── naps/                   # (可选) 旧版客户端缓存的拷贝；技能演出等已解包到 data/ 后可删
├── data/                       # 还原产物（查看器直接读）
│   └── <id>/                   #   角色 id，如 c010 / c101_01(皮肤) / eventscene_*
│       ├── <stem>.skel         #     骨骼数据（fb 姿态直接放根目录）
│       ├── <stem>.atlas        #     图集描述
│       ├── <page>.png          #     贴图页
│       ├── _icon.png           #     列表封面头像（Nikke-db 下载或本地渲染）
│       ├── cover/              #     半身姿态
│       ├── aim/                #     瞄准姿态
│       └── skillcut/           #     技能演出（本地解包才有）
│   ├── _thumbs/<id>/…webp      #   列表卡片用的封面 WebP 缩略图（gen_nikke_manifest.py 生成）
│   ├── _burst/<skillcut id>/   #   图鉴补下载的爆裂演出（gen_nikke_handbook.py）
│   ├── _api/<cXXX>.json        #   社区 API 角色详情缓存（gen_nikke_voices.py）
│   └── _l2d_index.json         #   缓存的 l2d.json 索引（角色名来源，索引拉取失败时兜底）
├── MISSING_BURST.md            # 缺少爆裂演出的皮肤清单（自动生成）
└── viewer/
    ├── nikke_manifest.json     # 查看器清单（姿态/Spine版本/分类/封面）
    ├── handbook.html      # 角色图鉴
    ├── spine_loader.js         # 按骨骼版本按需加载 4.0 / 4.1 运行时（两个页面共用）
    ├── nikke_handbook.json     # 图鉴数据（属性/时装/爆裂图层）
    └── voices/<cXXX>.json      # 图鉴语音（按角色拆分，按需加载）
```

**姿态 / 分类命名规律**：

| skel 名 | id | pose |
|---------|-----|------|
| `c010_00` | c010 | fb（立绘全身） |
| `c101_01` | c101_01（皮肤） | fb |
| `c010_cover_00` | c010 | cover（半身） |
| `c010_aim_00` | c010 | aim（瞄准） |
| `c233_00_skillcut` | c233 | skillcut（技能演出立绘，本地解包才有） |
| `EventScene_*` | eventscene_* | fb（活动剧情） |
| `liberation_* / MVG / Glass` | 同名 | fb（过场/剧情） |

manifest 分类（`categorize`）：`character` / `event` / `story` / `misc`。

---

## 三、拆解 → 重组工具链

依赖：`requests`（下载）、`UnityPy`（解本地 Unity 包）、`Pillow`（封面缩略图；没装时跳过）、`playwright` + Node（可选，渲染缺失的头像）。

### 路线 A：从 Nikke-db 拉取

```bash
cd nikke/scripts

# 1. 增量拉取：索引里的角色 + data/ 下索引外的已有角色，本地已完整的姿态跳过
python fetch_nikke.py                 # 全部角色
python fetch_nikke.py c010 c470       # 指定角色
python fetch_nikke.py --limit 60      # 前 60 个（快速验证）

# 2. 生成查看器 manifest，并同步数量到 index.html / README.md
python gen_nikke_manifest.py

# 3.（可选）为缺头像的条目，用无头浏览器渲染 Spine 生成 _icon.png，再重跑第 2 步让封面生效
#    需先在仓库根启动 http server，并在本目录 npm install --no-save playwright
#    （脚本是 ES 模块，不解析全局安装的包）；CHROMIUM_PATH 只在 playwright 和已装浏览器版本不匹配时需要
CHROMIUM_PATH=<chrome路径> node gen_thumbs.mjs http://127.0.0.1:8000 ../data
python gen_nikke_manifest.py
```

`update.py` = 第 1、2 步 + 图鉴数据（`gen_nikke_handbook.py`、`gen_nikke_voices.py`）。

### 角色图鉴（`viewer/handbook.html`）

图鉴的角色属性、时装、语音来自社区 API [`nikke-api.pages.dev`](https://nikke-api-docs.pages.dev)：

| 用途 | 地址 |
|------|------|
| 角色列表（职业 / 代码 / 武器 / 企业 / 爆裂阶段 / 时装 / 爆裂演出图层） | `https://nikke-api.pages.dev/api/nikkes` |
| 单个角色详情（台词 / 字幕 / 语音 / 声优） | `https://nikke-api.pages.dev/api/nikkes/<resourceId>` |
| 卡面图、语音音频（页面直接外链） | `https://sg-tools-cdn.blablalink.com/...` |
| 缺失的爆裂演出 Spine 文件 | `https://pub-bdd986c6ec274f53b01df62ac49e02e2.r2.dev/nikki/spine_carved/<id>/` |

```bash
cd nikke/scripts
python gen_nikke_handbook.py   # 在 gen_nikke_manifest.py 之后运行
python gen_nikke_voices.py     # 依赖 nikke_handbook.json；已缓存的角色不会重复请求，--refresh 强制刷新
```

- 角色 `resourceId` → `data/c%03d`，时装 `skinIndex` → `data/c%03d_%02d`。
- 爆裂演出在游戏里是**多层合成**的（背景 / 人物 / 前景特效三段动画同一时间轴叠加），
  API 的 `playback.layers` 给出了每层的动画名和背景层位移缩放，图鉴按此合成播放。
- 爆裂文件按 skillcut id 精确匹配本地：皮肤 / 本体的 `skillcut/` → 同名独立目录
  （如官方拼错的 `c017_00_slillcut`）→ 从 R2 下载到 `data/_burst/<id>/`。
- 仍然缺爆裂资源的皮肤见 [`MISSING_BURST.md`](./MISSING_BURST.md)，图鉴里「爆裂」按钮显示为禁用。

### 路线 B：从本地客户端缓存解包（旧版 naps 格式）

```bash
cd nikke/scripts
export NIKKE_LOCAL_ASSETS=<包含 naps/ 的目录>   # 默认 nikke/raw

python extract_local.py               # 扫全部 256 个桶
python extract_local.py --buckets 00 01   # 只扫指定桶
python extract_local.py --limit 30    # 前 N 个桶（快速验证）

python gen_nikke_manifest.py          # 再生成 manifest
```

`extract_local.py` 流程：遍历 `naps/` 下所有桶 → 检测文件头 → 对 `UnityFS` 明文包，
若含 `TextAsset(*.skel)` 则视为 Spine 包 → 提取 `.skel`/`.atlas` + atlas 引用的
`Texture2D` 贴图 → 按 skel 名解析 id/姿态归类。支持断点续跑（skel 已存在则跳过，skel 最后写入）。

### 脚本一览

| 脚本 | 作用 |
|------|------|
| `update.py` | 一键更新：`fetch_nikke.py` + `gen_nikke_manifest.py` + 图鉴数据 |
| `fetch_nikke.py` | 路线 A：从 Nikke-db CDN 增量拉 Spine 资源（多线程，跳过本地已完整的姿态，自动补漏索引外角色） |
| `extract_local.py` | 路线 B：从旧版客户端 naps 缓存解包明文 Unity 包 |
| `gen_nikke_manifest.py` | 扫 `data/` → 识别姿态 + Spine 版本 + 分类 + 封面 → 生成 manifest 和封面缩略图，同步计数 |
| `gen_thumbs.mjs` | 无头浏览器渲染 Spine → 自动裁剪透明边 → 为缺头像的条目生成 `_icon.png` |
| `gen_nikke_handbook.py` | 角色图鉴数据：社区 API 属性 / 时装 / 卡面 / 爆裂合成图层 → `viewer/nikke_handbook.json`；缺失的爆裂演出下载到 `data/_burst/`，仍缺的写入 `MISSING_BURST.md` |
| `gen_nikke_voices.py` | 角色语音：社区 API 台词 / 字幕 / ja·ko·en 音频地址 / 声优 → `viewer/voices/<cXXX>.json`（原始响应缓存在 `data/_api/`） |
| `common.py` | 共用小工具（atlas 贴图页解析等） |
| `config.py` | 数据源 URL / 姿态 / 代理 / 本地资源目录配置 |

---

## 四、关键技术点

**1. Spine 版本自适应**
读 `.skel` 头部（前 64 字节内匹配 `[34]\.[0-9]+\.[0-9]+`）拿到版本串（`4.0.x` / `4.1.x`），
只取主次版本（`4.0` / `4.1`）。前端据此选择 `spine-player4.0.js` / `spine-player4.1.js`
（`shared/vendor/`，EsotericSoftware 官方 spine-player）。两个运行时共约 1 MB，
由 `viewer/spine_loader.js` 在第一次打开对应版本的模型时才加载，列表页不下载。

**2. 正确渲染（预乘 alpha）**
必须 `premultipliedAlpha: true` + 透明背景。早期用 pixi-spine 未处理预乘 alpha
导致立绘发灰/发黑；改用官方 spine-player 后还原正确。

**3. 动画回退**
部分 skillcut / 剧情场景模型默认动画名不是 `idle`。查看器在 `success` 回调里
按实际可用动画智能选择：默认名 → 含 `idle` 的 → 第一个，避免报错。

**4. 封面缩略图**
优先用 Nikke-db 渲染好的头像图标 `si_{id}_00_s.png`（存为 `_icon.png`）；
缺失时用无头浏览器渲染 Spine、自动裁剪透明边生成缩略图，避免直接显示打乱的 atlas 碎片。
少数几乎全透明的模型（如 `anarchyorr_glass_front*_chap7` 玻璃叠层）渲染不出内容，仍用首张贴图页。
`gen_nikke_manifest.py` 再把封面转成高 440px 以内的 WebP（`data/_thumbs/`，写入清单 `thumb` 字段，增量），
列表卡片读它，读不到时回落原图；全部卡片图约 146 MB → 11 MB。

**5. 角色名**
manifest 的显示名来自现有 manifest（保留历史名字）和缓存的 `l2d.json` 索引；
索引里带 `f` 字段的活动条目，`data/{f 小写}/` 目录也会用同一个名字。

---

## 五、版权说明

仅用于个人学习研究。Spine 立绘 / 模型版权归属 NIKKE（SHIFT UP / Level Infinite），
请勿商用或公开再分发。
