# 碧蓝航线（Azur Lane）数据源与工具说明

本文说明碧蓝航线美术资源（立绘 / Live2D）的**数据来源**、**本地文件位置**、
以及**拆解 → 重组**用到的工具链。所有脚本在 `azur_lane/scripts/`。

---

## 一、数据源（全部来自官方 CDN + 社区元数据）

碧蓝航线不需要拿到游戏本体安装包，资源直接从 **Yostar 官方 CDN** 按需下载。
流程是：先跟**版本网关**握手拿到最新版本号 → 用版本号拉 **hash 清单** → 按清单里的
md5 从 CDN 拉原始 Unity bundle。

### 1. 官方资源 CDN / 版本网关

| 用途 | 地址 | 说明 |
|------|------|------|
| 资源 CDN（EN 国际服） | `https://blhxusstatic.yo-star.com/android` | Yostar 官方静态资源 CDN |
| 版本网关（EN 国际服） | `blhxusgate.yo-star.com:80` | raw TCP + protobuf 握手拿版本号 |
| 资源 CDN（CN bilibili 服） | `https://line3-patch-blhx.bilibiligame.net` | 国服 CDN |
| 版本网关（CN bilibili 服） | `line1-login-bili-blhx.bilibiligame.net` | 国服网关 |

配置位置：`azur_lane/scripts/config.py`
```python
CDN  = "https://blhxusstatic.yo-star.com/android"
GATE = ("blhxusgate.yo-star.com", 80)
```
切换 CN 服：把上面两行改成 bilibili 服地址即可。

### 2. 资源下载 URL 规则

- **hash 清单**：`{CDN}/hash/{versionhash}`
  （`versionhash` 由 gate 握手后返回，见 `parse_version_string`）
- **资源文件**：`{CDN}/resource/{md5}`
  （`md5` 取自 hash 清单 CSV 的第 3 列）

我们关注两类整包资源（`config.py` 的 `WANT_TYPES`），另有两类只按需取文件（`AUX_TYPES`）：

| 版本 hashname | 本地清单名 | 内容 |
|---------------|-----------|------|
| `paintinghash` | `PAINTING` | 立绘贴图碎片图集 |
| `l2dhash` | `L2D` | Live2D 模型包（moc3 / 贴图 / physics / 动作） |
| `azhash` | `AZL` | 杂项总清单（只按需取 `shipyardicon/*` 图鉴头像，不整包下载） |
| `cvhash` | `CV` | 语音清单（`cue/cv-<语音键>[-battle/-gift].b`，角色图鉴用） |

> 新客户端发版后，部分未改动文件随 APK 内置，CDN 上新 md5 会 404；
> 图鉴资源下载会依次回落到 `config/hashes_prev/` 里上次的 md5。

### 3. 角色分组 / 发布顺序（社区元数据）

CDN 上的资源文件名不含"这是哪个角色的哪个皮肤"这类信息，需要外部元数据补充。

| 内容 | 来源 |
|------|------|
| 皮肤分组 / 发布顺序 / 中英文名 | 社区数据库 [`Fernando2603/AzurLaneData`](https://github.com/Fernando2603/AzurLaneData) 的 `sharecfgdata/ship_skin_template.json`（含 jsDelivr 镜像与 Lua 备源，详见下文「元数据为何不自己解官方文件」） |

本地缓存位置：`azur_lane/config/cfg_json/ship_skin_template.json`
（由 `fetch_metadata.py` 自动拉取，也是 `update.py` 的第一步）
- 提供 `painting`（立绘名）→ `ship_group` / `id` / `name` / `shop_id` 的映射
- 分组键 = 皮肤 `id`
- **排序键 = `shop_id`**（商店上架序号，随版本递增，是真实发布次序）。
  注意皮肤 `id` = `ship_group*10 + group_index`，只是舰船编号，与发布时间无关，
  早期误用它排「最新」会把新皮排到中间

### 4. 角色图鉴（CN 配置表 + 官方语音）

| 内容 | 来源表 |
|------|------|
| 图鉴顺序 / 分类（角色·联动·方案舰·META） | `ship_data_group`（`handbook_type` + `index_id`，跳过 `hide`） |
| 中文名 / 稀有度 / 阵营 / 舰种 / 特殊标签 | `ship_data_statistics`、`ship_data_by_type` |
| 换装列表 / 名称 / CV | `ship_skin_template`、`voice_actor_cn` |
| 台词文本 / 语音包号 | `ship_skin_words`（`voice_key`）、`ship_skin_words_extra`（好感度追加） |
| 台词项 → 音频 cue / L2D 动作 | `character_voice`（`resource_key` / `l2d_action`） |
| `{namecode:N}` 占位名 | `name_code` |

以上均取 [`AzurLaneTools/AzurLaneLuaScripts`](https://github.com/AzurLaneTools/AzurLaneLuaScripts)
的 **CN** 目录原始 Lua（raw + jsDelivr 双镜像，条目数校验 + 原子写入），由 `lua_table.py`
解析表字面量（不执行 Lua），缓存在 `cache/cfg_lua/`。筛选项与判定复刻客户端
`ShipIndexCfg` / `ShipIndexConst`。

**语音**：官方 `cue/cv-*.b` 是 CRI ADX2 ACB（内嵌 AWB，HCA 编码 + 碧蓝航线密钥）。
[vgmstream](https://github.com/vgmstream/vgmstream)（版本见 `config.VGMSTREAM_RELEASE`，自动下载到
`azur_lane/tools/`）内置该密钥，按 cue 名解出 wav，再由 ffmpeg 转 **Opus 32 kbps 单声道 .webm**。
每个语音包目录的 `.src.json` 记录来源 md5，未变化则跳过；原始包解码后即删除。

台词 ↔ 语音 ↔ 动作的对应复刻客户端 `ShipWordHelper.GetWordAndCV`：

- 语音包 = 皮肤的 `voice_key`；`0`/`-2` 用默认皮的包，`-1` 无语音
- cue = `resource_key`；换装有专属台词且 `voice_key == 0` 时为 `<cue>_<group_index>`（如 `login_4`、`main_1_4`），缺失时回落默认皮
- 好感度追加台词 cue 追加 `_ex<阈值>`（如 `login_ex1100`）；`main_extra` 接在主界面句之后编号（`main_4_ex1100`…）
- L2D 动作 = `l2d_action`（如 `touch_body`、`wedding`）。还原出的 motion3 都是 Loop 且与语音不等长，
  前端以语音结束为准切回 `idle`；另按语音音量驱动 `ParamMouthOpenY` 做口型同步

---

## 二、本地文件位置

```
azur_lane/
├── config/
│   ├── hashes/                 # 拉下来的版本清单 CSV（path,size,md5）
│   │   ├── PAINTING.csv
│   │   ├── L2D.csv
│   │   ├── AZL.csv
│   │   └── CV.csv
│   ├── hashes_prev/            # 上一次的清单，用于增量对比（update.py 生成）
│   └── cfg_json/
│       └── ship_skin_template.json   # 社区元数据（分组/排序）
├── cache/
│   ├── cfg_lua/                # 图鉴用 CN 配置表 Lua 原文
│   ├── l2d_events.json         # Live2D 动作事件缓存（动作语音/结束点，gen_l2d_touch.py）
│   └── AssetBundles/           # 下载的原始 Unity bundle（还原后可删，见下方注意）
│       ├── painting/           #   立绘 bundle（*_tex）
│       └── live2d/             #   Live2D bundle
├── data/                       # 还原产物（查看器直接读）
│   ├── paintings/<name>.png    #   立绘完整 PNG
│   ├── shipyardicon/<name>.png #   图鉴卡片头像
│   ├── thumbs/                 #   列表卡片用 WebP 缩略图（gen_thumbs.py）
│   │   ├── paintings/<name>.webp
│   │   └── shipyardicon/<name>.webp
│   ├── voice/<语音键>/<cue>.webm #  角色语音（Opus，全量约 2 GB）
│   └── models/<name>/          #   Live2D 一整套
│       ├── <name>.moc3
│       ├── <name>.model3.json
│       ├── <name>.physics3.json
│       ├── texture_*.png
│       └── motions/*.motion3.json
├── tools/vgmstream/            # 语音解码器（自动下载，不入库）
└── viewer/
    ├── manifest.json           # 查看器清单（分组/代表图/排序，脚本生成）
    ├── handbook.json           # 角色图鉴列表（gen_handbook.py 生成）
    ├── handbook/<group>.json   # 各角色每套换装的台词/语音/动作
    └── handbook.js / .css      # 图鉴前端
```

> **注意**：`cache/AssetBundles/` 是原始下载缓存，`data/` 才是还原后可直接展示的产物。
> 增量对比靠 `config/hashes_prev/` 和 `scripts/.paint_done.txt`，不依赖这里的 bundle，
> 所以还原完成后可以删掉它（约 11 GB）：之后的增量更新只会重新下载有变化的包。
> 但 `--full` 全量重建或 `build.py` 单独重跑时需要重新下载全部 bundle。
> `cache/l2d_events.json` 要保留：删了 bundle 后，动作语音和结束点只能从这份缓存里读。
> 清单 CSV 的每行是 `path,size,md5`。

---

## 三、拆解 → 重组工具链

依赖（`requirements.txt`）：
- `azlassets` —— 碧蓝航线资源工具（版本握手 + 拉 hash 清单）
- `UnityPy` —— 解析 Unity AssetBundle
- `Pillow` / `numpy` —— 立绘 Mesh 重建
- `requests` / `PySocks` —— 下载 + SOCKS/HTTP 代理

### 全流程（一键）

```bash
cd azur_lane/scripts
python update.py          # 增量更新：只处理变化的资源
python update.py --full   # 全量重下重建
```

`update.py` 流程：
1. 拉社区元数据（多源回落，失败不阻断，见下节）
2. 握手拿版本 → 下载最新 hash 清单到 `config/hashes/`
3. 与 `config/hashes_prev/` 比对，找出新增/变更（md5 不同）的资源
4. 下载变化的 bundle（对变化项强制 md5 校验）→ 还原立绘/模型/动作 → 生成立绘卡片缩略图
5. 刷新 `viewer/manifest.json`
6. 角色图鉴：拉 CN 配置表 → 增量下载头像/语音 → 生成头像缩略图 → 生成 `viewer/handbook.json`；
   最后回写首页/README 计数，保存本次清单供下次对比

可选参数：`--full` 全量重建，`--skip-meta` 跳过元数据更新，`--skip-handbook` 跳过图鉴，
`--skip-voice` 图鉴不下载语音。语音转码需要 PATH 里有 `ffmpeg`。

### 分步（调试）

| 脚本 | 作用 |
|------|------|
| `fetch_metadata.py` | 拉社区皮肤元数据（多源回落 + 完整性校验 + 原子写入） |
| `fetch_manifests.py` | gate 握手拿版本 → 下载各类型 hash 清单 CSV |
| `dl_from_csv.py [PAINTING\|L2D]` | 按清单多线程下载 bundle（断点续传，按 size 跳过已有） |
| `dl_from_csv.py --verify L2D` | 同上但额外比对 md5，可发现「内容变了但字节数没变」的改动 |
| `build.py painting` | 立绘还原（子进程串行，防内存崩溃，可断点续传） |
| `build.py live2d` | Live2D 还原（moc3 + 贴图 + physics + 动作） |
| `rebuild_painting.py <tex> <out.png>` | 单张立绘重建（供调试） |
| `extract_live2d.py <bundle> <dir> <name>` | 单个 Live2D 模型提取（供调试） |
| `motion_convert.py <bundle> <dir>` | 单个 bundle 的动作转换（供调试） |
| `gen_manifest.py` | 生成查看器 manifest（分组/代表图/排序） |
| `gen_thumbs.py [paintings\|icons] [--force]` | 生成列表卡片用 WebP 缩略图（增量，原图删除时同步清理） |
| `fetch_handbook_meta.py` | 拉图鉴用 CN 配置表（Lua）到 `cache/cfg_lua/` |
| `fetch_handbook_assets.py [--icons] [--voice <键...>] [--limit N]` | 下载图鉴头像 / 解码语音包 |
| `gen_handbook.py` | 生成 `viewer/handbook.json` 与 `viewer/handbook/*.json` |
| `gen_l2d_touch.py` | 生成 `viewer/l2d_touch/*.json`（动作语音 / 分步触摸规则） |

### 元数据为何不自己解官方文件

官方 CDN 上**确实有**这份配置表（`AZL.csv` 里可见
`sharecfgdata/ship_skin_template,3947871,3a7795ce...`，按 `{CDN}/resource/{md5}` 能正常下载），
但它是蛮啾自定义的二进制容器，实测：

| 检测项 | 结果 |
|--------|------|
| 文件头 | `e8 0a 08 08`，**无 `UnityFS`**，UnityPy 解出 0 个对象 |
| zlib / gzip / zip | 全部失败（6 种偏移 × 3 种 wbits） |
| 单字节 XOR / 取反 | 256 个 key 全试，无命中 |
| 明文字段名 | `painting` / `shop_id` / `wuzang_4` 均搜不到 |

字符串表也被编码过，要解需反编译 `libil2cpp.so` 找反序列化函数，属逆向工程范畴。
社区仓库的数据正是别人做完这步后 dump 的结果，故直接复用。

多源配置在 `config.py` 的 `SKIN_TPL_SOURCES`，按序尝试，第一个通过校验的即采用：

| 源 | 格式 | 说明 |
|----|------|------|
| `Fernando2603/AzurLaneData` (raw) | JSON | 主源，`sharecfgdata/` 下的完整版 |
| 同上的 jsDelivr 镜像 | JSON | 换 host，raw.githubusercontent 被墙/重置时兜底 |
| `AzurLaneTools/AzurLaneLuaScripts` | Lua | 原始 Lua 脚本，更新更勤，由 `parse_lua()` 转换 |

保护机制：
- **完整性校验**：带 `painting` 的条目数须 ≥ `SKIN_TPL_MIN_ENTRIES`(2000)。
  上游 `sharecfg/`（注意不是 `sharecfgdata/`）下有个 148 KB 残缺版，`painting` 解析结果为 0，会被拦下
- **防回退**：新数据条目数少于本地现有时跳过（除 `--force`）
- **原子写入 + 失败保留**：写临时文件再 `os.replace`；所有源都失败时不动现有文件，仅告警


### 关键技术点

**1. 立绘重建（`rebuild_painting.py`）**
碧蓝航线立绘贴图是**打乱的碎片图集**，无法直接看。重建方法：
- 用 UnityPy 从 bundle 里取出 `Texture2D`（图集）和 `Mesh`（顶点 + UV）
- 对 Mesh 的每个三角形，做「源(UV→图集像素) → 目标(顶点→画布像素)」的仿射变换
  （`PIL.Image.transform(AFFINE)`），把碎片重排回完整立绘
- 边缘处理：剔除三角形 mask 内 `alpha < 24` 的垃圾像素（图集透明区 RGB 常是深灰值，
  强贴会在脸上出现灰块），保留中高 alpha 的抗锯齿边缘
- 支持多贴图合成、mesh 去重

**2. Live2D 提取（`extract_live2d.py`）**
从 bundle 提取：`moc3`（MonoBehaviour 里 magic=`MOC3` 的 `_bytes`）、贴图
（Texture2D）、physics（TextAsset）、生成标准 `model3.json`。

**3. 动作转换（`motion_convert.py`）**
Live2D 动作在 Unity 里是 `AnimationClip` 的 `StreamedClip` + `ConstantClip` 二进制曲线。
转换方法：
- 用 binding path 的 **CRC32** 反查 Live2D 参数名（如 `Parameters/ParamAngleX`）
- 解 StreamedClip 的 Hermite 曲线系数（取 `coeff[3]` 作为该帧 value）
- 组装成标准 `motion3.json`（Linear segment）

**4. 分组（`gen_manifest.py`）**
- 分组键 = 皮肤 id（`ship_skin_template.json`），id 递增对应发布顺序
- 代表图优先级：`_n_rw > _rw > _n > main > 其他 > 部件`
- moc3 版本从文件头 offset 0x04 读取（1=Cubism3.0 … 5=5.0）

---

## 四、网络说明

- 脚本默认走本地代理 `127.0.0.1:7897`（海外 CDN，国内需要）。
  海外服务器 / GitHub Actions 上把 `config.py` 的 `USE_PROXY = False`。
- gate 握手是 **raw TCP socket**（不走 HTTP 代理），代理时用 **SOCKS5**；
  资源下载走 HTTPS（HTTP 代理）。

---

## 六、3D 宿舍（Dorm3D / 宿舍计划）

3D 宿舍不走官方 CDN（官方 bundle 是 Unity 自研 toon 管线，转换成本高），
复用社区已解包并转成 glTF 2.0 的资产：

| 内容 | 来源 |
|------|------|
| 元数据 | `https://data.nagami.moe/dorm3d/EN/index.json` 与 `.../girls/<slug>.json` |
| 资产 | `https://azlassets.nagami.moe/EN/` + 元数据里的相对路径 |

资产类型（相对路径前缀）：

| 前缀 | 内容 |
|------|------|
| `dorm3dpose/outfit/<id>.glb` | 角色换装模型（骨骼 + BlendShape 表情 + WebP 贴图） |
| `dorm3dpose/pose/<id>.glb` | 姿势/交互骨骼动画（含状态机与角色-家具定位） |
| `dorm3dmodel/furniture/<id>.glb` | 家具（静态，局部原点） |
| `dorm3dmodel/item/<id>.glb` | 房间收藏物品 |
| `dorm3d/select/…` `dorm3d/icon/…` 等 | 界面图（卡片/头像/图标，WebP） |

### 同步与构建

```bash
python azur_lane/scripts/fetch_dorm3d.py               # 缺什么补什么（约 1100 个文件）
python azur_lane/scripts/fetch_dorm3d.py --meta-only   # 只更新 manifest（快）
python azur_lane/scripts/fetch_dorm3d.py --jobs 6      # 并发数
```

产物：`azur_lane/data/dorm3d/{outfit,pose,furniture,item,char,card,icon,meta}/`，
清单写入 `azur_lane/viewer/dorm3d_manifest.json`（含每套换装的槽位、家具目录、
姿势列表与状态机信息），全部在 gitignore 内，不随仓库分发。

### 页面（`azur_lane/viewer/`）

- `dorm3d.js` + `dorm3d.bundle.js`：查看器逻辑。bundle 由 esbuild 打包
  （Windows 下 `python -m http.server` 把 `.js` 发成 `text/plain`，ES module
  会被浏览器拒收，所以页面加载经典脚本 bundle）：
  ```bash
  npx esbuild azur_lane/viewer/dorm3d.js --bundle --format=iife --minify \
    --target=es2020 --alias:three=./shared/vendor/three/build/three.module.js \
    --outfile=azur_lane/viewer/dorm3d.bundle.js
  ```
- `dorm3d_toon.js`：卡通渲染着色器（近似游戏内 `blhx/character/toon_lit_char_dormitory`）。
  材质参数全部取自 glb `extras` 里的原 shader 字段（`_RampMap`/`_ILMMap`/
  `_DepthDiffShadowTint`/`_OutlineWidth` 等），描边用反向外壳 + 按位置平均的平滑法线。
- 单一宿舍界面：进入后默认为空舞台，右侧「角色 / 动作 / 家具姿势」面板统一提供角色、换装与姿势选择；家具姿势按家具分类。顶栏「移动场景」可拖动场景中心或用方向按钮微调。

### 已知取舍

- 社区源**没有整套房间模型**（墙/地板/窗户），宿舍界面使用一整块自建日式榻榻米地板（连续的蔺草编织纹理，无草席分格/接缝），不再绘制墙面和腰线。
- 家具在房间里的摆放坐标同样是自定的锚点（数据里只有家具局部坐标）。
- 角色-家具定位是准确的：姿势 glb 内嵌 `place.matrix`（角色相对家具的 4×4），
  坐沙发/躺床等贴合度与游戏一致。
- 交互动作（摸头/拍打等）是姿势 glb 的**骨骼动画状态机**：
  `start` 状态（一次性反应动画）→ `next` 状态（循环待机），前端按此还原。

---

## 五、版权说明

仅用于个人学习研究。立绘 / Live2D / 3D 模型 / 语音版权归属碧蓝航线
（Manjuu / Yongshi / Yostar），3D 转换资产来自 nagami.moe 社区项目，
请勿商用或公开再分发。
