# 游戏资源画廊 · Game Artifact Gallery

在本地浏览《碧蓝航线》《胜利女神：NIKKE》和《蓝色星原：旅谣》的角色图片与动画。仓库提供静态查看器、提取与重建脚本，不提供开箱即用的游戏素材包。

| 游戏 | 当前可浏览 | 资源与提取说明 |
| --- | --- | --- |
| 碧蓝航线 | 仿游戏的角色图鉴（换装 + 台词语音联动 Live2D 动作）、按皮肤分组的立绘、可交互的 Live2D 模型与动作 | [资源说明](azur_lane/DATASOURCE.md) |
| 胜利女神：NIKKE | Spine 全身、掩体、瞄准姿态，以及技能与剧情演出 | [资源说明](nikke/DATASOURCE.md) |
| 蓝色星原：旅谣 | 角色界面图、图片、立绘候选、头像、时装、魂粹图、原始 Live2D 贴图与可播放的 Spine 4.2 动画 | [资源说明](azur_promilia/DATASOURCE.md) |

## 快速开始

有本地资源时，只需 Python 3。在**仓库根目录**启动静态服务器：

```bash
python -m http.server 8000 --bind 127.0.0.1
```

打开 [画廊首页](http://127.0.0.1:8000/)，或直接进入 [碧蓝航线](http://127.0.0.1:8000/azur_lane/viewer/)、[NIKKE](http://127.0.0.1:8000/nikke/viewer/)、[蓝色星原：旅谣](http://127.0.0.1:8000/azur_promilia/viewer/)。不要直接双击 HTML：查看器需要通过 HTTP 读取本地清单和资源。

如果卡片没有图片或动画，先按下方对应流程准备本地数据。运行提取脚本前安装依赖：

```bash
python -m pip install -r requirements.txt
```

## 准备资源

以下命令均从仓库根目录运行。版本、地区和客户端缓存不同，实际提取数量也会变化。

### 一键更新所有游戏资源

```bash
python update_all.py            # 一键增量更新全部三个游戏
python update_all.py --push     # 更新并自动 commit & push 到当前分支
python update_all.py --full     # 全量更新
```

也可以单独更新各游戏：

### 碧蓝航线

```bash
python azur_lane/scripts/update.py             # 增量下载、还原、刷新清单
python azur_lane/scripts/update.py --full      # 全量重建
python azur_lane/scripts/update.py --skip-meta # 跳过社区元数据更新
```

当前记录：

- **立绘**：6342 张（按皮肤分组，3270 个皮肤组）
- **Live2D**：279 个模型，支持动作选择、平移、缩放和视线跟随。
- **角色图鉴**：915 名角色（按游戏图鉴顺序与分类/筛选），点击台词播放官方语音并触发对应 Live2D 动作。语音转码需 `ffmpeg`，全量约 2 GB；`--skip-voice` 可跳过。
- 列表卡片读 `azur_lane/data/thumbs/` 下的 WebP 缩略图（更新时自动生成，也可单独运行 `python azur_lane/scripts/gen_thumbs.py`）；缺缩略图时回落原图。

更新脚本默认使用国际服资源源；代理与服务器配置见 [`azur_lane/scripts/config.py`](azur_lane/scripts/config.py)。更新会比对资源清单，只下载变化的包，重建图片/模型后刷新查看器清单和计数。角色分组与发布顺序来自社区元数据，详情见 [碧蓝航线资源说明](azur_lane/DATASOURCE.md)。

### 胜利女神：NIKKE

常规角色姿态可从社区 [Nikke-db](https://github.com/Nikke-db/Nikke-db.github.io) 获取。也可读取自己的本地客户端缓存，补充技能演出和活动场景；本地 `NKAB` 包当前不支持。

```bash
python nikke/scripts/update.py             # 一键从 CDN 增量拉取新资源并刷新清单
python nikke/scripts/fetch_nikke.py        # 底层拉取脚本；可指定角色 ID 或 --limit N
python nikke/scripts/gen_nikke_manifest.py
```

使用本地缓存时，先将环境变量 `NIKKE_LOCAL_ASSETS` 指向包含 `naps/` 的目录（默认 `nikke/raw/`），再执行：

```bash
python nikke/scripts/extract_local.py
python nikke/scripts/gen_nikke_manifest.py
```

画廊按资源版本加载 Spine 运行时，可切换动作。首页记录为 903 套 Spine、527 套角色资源；两者不是可相加的数量。列表卡片读 `gen_nikke_manifest.py` 生成的 WebP 缩略图。更多参数和封面生成见 [NIKKE 资源说明](nikke/DATASOURCE.md)。

### 蓝色星原：旅谣

```bash
python azur_promilia/scripts/update.py                              # 一键提取（自动检测安装路径）
python azur_promilia/scripts/extract_assets.py --game "<AzurPromilia_Game 的路径>"
python azur_promilia/scripts/extract_spine.py --game "<AzurPromilia_Game 的路径>"
```

**可选：为 Spine 卡片生成封面。** 这一步使用和画廊相同的 Spine Player 渲染模型并截取动作帧，不显示图集碎片。脚本自动启动临时回环服务，不依赖上面启动的静态服务器。

```bash
python -m pip install playwright
python -m playwright install chromium
python azur_promilia/scripts/gen_spine_previews.py
```

重复运行只生成缺失或源包变化的封面；加 `--force` 可重建，也可传入 `spi_1_241` 等模型名只处理指定项目。没有生成封面时，卡片会使用可用的角色头像或保留点击播放入口。

- 本地样本包含 82 套完整配对的 Spine，以及 68 张角色相关图片和 8 张原始 Live2D 贴图。图片中有 UI、头像和时装，不能当作完整立绘计数。首页从本地清单读数，角色图片计数不包含原始贴图。
- Live2D 原图的块状部件是模型纹理，单独归类为 **Live2D 贴图**。这不是已还原的 Cubism 模型；Cubism 模型、动作和 3D 资源仍未恢复。
- 只有提取到对应资源时才显示“立绘候选”分类；候选图片是否为完整立绘仍需确认。
- 图片、骨骼、贴图页、封面和清单都写入被 Git 忽略的 `azur_promilia/data/`。图片卡片读 `extract_assets.py` 顺带生成的 WebP 缩略图，点开预览时才加载原图。

## 目录结构

```text
index.html               # 画廊首页
azur_lane/               # 碧蓝航线：资源更新、立绘重建、Live2D
nikke/                   # NIKKE：社区下载、本地提取、Spine 查看器
azur_promilia/           # 蓝色星原：旅谣：本地提取、分类浏览、Spine 封面
shared/vendor/           # 查看器共用的运行时和授权文件
requirements.txt         # 资源处理脚本的 Python 依赖
```

蓝色星原提取脚本的测试：

```bash
python -m unittest discover -s azur_promilia/tests -v
```

## 使用与版权

本项目仅供个人学习与研究。游戏图片、模型、动画及其他素材的版权归各自权利方所有；请在本地保存，不要将提取产物提交到 Git、商用或公开再分发。Spine 运行时的使用条件见 [Spine Runtimes License](shared/vendor/SPINE-RUNTIME-LICENSE.txt)。
