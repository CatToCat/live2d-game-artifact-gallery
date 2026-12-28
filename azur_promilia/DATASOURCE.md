# 蓝色星原：旅谣资源研究

## 本地验证

- 游戏目录是 `AzurPromilia_Game`，不是启动器版本目录 `1.0.2.2`。基座在 `AzurPromilia_Data/StreamingAssets/.res/default_package`，更新包在 `AzurPromilia_Data/.res/default_package/BundleFiles`。
- 本机基座约 9258 个、更新包约 965 个 `.r` 文件。两处各抽样的 UnityFS 文件可用 UnityPy 1.25.2 解码，实际使用的 fallback 为 `2022.3.62f3`。文件头的版本字符串为空，不应据此推断所有客户端版本相同。
- 已观察到 `Assets/Arts/Live2d/SoulEssence/` 的 Cubism 贴图、prefab 和 controller，不能将单张贴图视为完整模型；角色 3D 资源也存在。另确认了 Spine 4.2.20 动态角色资源，因此社区所称“Live2D”不一定就是 Cubism。
- 对更新包 default_package（约 965 个包）和基座 default_package（约 9258 个包）做过一次只读类型/路径盘点：共见 38 条路径含 `Live2d`/`Cubism`（含通用 shader，不代表 38 个角色模型），3954 个包含 `AnimationClip` 类型，1540 个包含 `Mesh`。这些是包级候选数，不是角色资源数或完整覆盖率。`HeroHeadBig` 目录在两个版本里都发现 `112001` 图标路径。
- 首轮筛选提取 6 张；扩充 HeroGrade、HeroGet、GachaHero 和魂粹路径后，再来一轮补充魂粹插画（SoulEssenceL / Face / M / Select / NotSelect）、抽卡自选角色图，当前共 98 张图片、覆盖 40 个编号（其中 14 个为 `soul-` 编号），0 个包读取失败。这些仍包括头像、界面裁切图与时装图，不等同于完整人物立绘。
- 已确认的 Cubism 样例：角色 `104001` 的贴图在 `d4wskrr3jzu2fzanzafyg.r`，模型 prefab/asset/controller 在 `fmthhnnrepgdjzfkj9zfw.r`。模型有大量 MeshFilter/MeshRenderer/MonoBehaviour 组件；要还原 Web 模型还需解析依赖、Cubism 数据和动作格式。
- 已扫描 default、raw_streaming、raw_nostreaming、raw_base、static 的基座和增量包：发现 **82 套完整 Spine 4.2.20 资源**，其中 75 套关联 55 个角色 ID，另 7 套为 `pre_gacha` / `spi_1` 命名的资源。UnityPy 解包失败为 0；早先 7 个“缺角色 ID”的诊断已改为可提取的通用 Spine 条目。此统计是本地包中完整配对的 Spine 集合，不包含未识别格式或跨包依赖项目。增量包优先于基座同 ID 同 stem。`python azur_promilia/scripts/extract_spine.py --bundle <文件名>` 可定向重建；结果在被 Git 忽略的 `data/spine/` 和 `data/spine_manifest.json`。
- 当前页面用官方 `@esotericsoftware/spine-player@4.2.108` 将骨骼、atlas 和贴图页实时还原为角色动画；卡片不再把 atlas 碎片当作立绘。Player JS 来自 `https://unpkg.com/@esotericsoftware/spine-player@4.2.108/dist/iife/spine-player.js`，SHA-256 为 `87fc1000ba9f6584d178e3d2af7f98da699c041c33931310d9e9c1fe1e189408`。对应授权文本在 `shared/vendor/SPINE-RUNTIME-LICENSE.txt`；使用方需自行确认 Spine Runtimes License Agreement 的适用条件。
- Spine 提取脚本默认扫描五类常见包（`default_package`、`raw_streaming_package`、`raw_nostreaming_package`、`raw_base_package`、`static_package`）的基座与更新目录；`raw_streaming_package` 中包含非 UnityFS 文件，脚本会跳过。仍未解析 YooAsset 清单中的完整依赖和更新覆盖关系，因此扫描结果不等于游戏全量资源完整性保证。
- 当前脚本按容器路径筛选角色头像、部分立绘和时装图，并通过容器指针提取 Sprite 或 Texture2D；依赖位于其他包时可能无法渲染，会显示错误。基座先扫描、更新包后扫描，相同资源路径以后者为准，但不能保证排除旧版独有路径。
- 已盘点但未收录的路径：`SoulessenceBg`（37 张 2048×1153 界面虚化背景）、`SoulEssenceS` / `SoulEssenceB`（魂粹小图标与相框缩略图）、`tex_icon_item_hero_grade_head_*`（道具图标），以及 `Assets/Arts/Character/Avatar/**` 下约 2400 条 3D 模型网格贴图。它们不是可独立展示的立绘，因此仍留在本地包中。魂粹脸图为魂粹界面裁切图，部分带明显景深虚化，画廊按原样展示，不做修饰。
- 早期全量扫描曾把整个 bundle 的贴图误放入每条匹配路径下；当前实现改为解析容器指针并优先 Sprite，但仍需继续验证。

### 视频（CRI USM）

- `raw_streaming_package` 不是 UnityFS：其中以 `CRID` 开头的是 CRI USM 视频（基座 378 个、增量 11 个），`AKPK` 是 Wwise 音频包，其余多为原始二进制或 Lua 数据。
- 视频为 VP9，使用 CRI 传统 XOR 加密。key `0x0047FB45F9E40C93` 由 [UsmDiviner](https://github.com/Senkin219/UsmDiviner) 从视频流反推得到，本地 389 个 USM 全部能解码。所有样本都没有音轨。
- `python azur_promilia/scripts/extract_videos.py` 用 wannacri 解密，再用 ffmpeg 无损封装为 WebM（不转码），输出到 `data/videos/` 和 `data/video_manifest.json`，全量约 9.7 GB。需要 `pip install wannacri` 并安装 ffmpeg。
- USM 和清单里都没有原始文件名。`python azur_promilia/scripts/scan_video_refs.py` 读取 Timeline 中 `CriManaClip` 的 `m_moviePath` / `m_clipDuration`，只接受时长双向唯一的匹配：106 个引用路径中有 46 个对上了视频（剧情 34、魂粹 7、抽卡角色登场 `Gacha/usm_hero_video_gacha_<ID>` 4、Boss 登场 1），并把路径写入 `video_manifest.json` 的 `movie_path`，画廊会显示该路径且可按它搜索。其余视频只能按画面判断：1276×570 的短片多为玩法和技能演示。

### 大招 / 技能动画

- UnityFS 包中能找到的组成部分：角色动作 `Character/Animation/3C/<ID>/Base/anim_*@Skill*.anim`、武器动作 `Character/Weapon/Battle/<ID>/Animation/*@Skill3*.fbx`、特效 `Effect/Battle/Skill/Characters/<ID>/`、少量 cut-in Timeline（如 `pre_108005_skill1_cutin.prefab`）、界面用的 `@UISkill` 动作。
- 这些都是分散的零件，需要在 Unity 中把模型、动作、特效、镜头组合起来才能还原，网页 Spine 播放器无法直接播放。`python azur_promilia/scripts/index_bundles.py` 可生成全量路径和类型索引 `data/bundle_index.jsonl`（约 65 MB，可随时重建），用于定位资源。`extract_part.py` / `scan_video_refs.py` 依赖这份索引。
- **已验证（104001 的 p1 时装）**：动作可以绑定播放。角色是部件式拼装：`Program/Avatar/PV/Prefab/pre_1_06_104001_p1.prefab` 提供骨架和 Animator，mesh 引用为空；prefab 里的 MonoBehaviour 列出部件名（`1_06_cloth_012`、`1_06_hair_010`、`1_06_head_001`），网格分别在 `Character/Avatar/1/Mesh/<部位>/06/<编号>/Model/*.fbx` 或 `Character/Part/ast_*.asset` 中。
  1. `python azur_promilia/scripts/decrypt_bundles.py <PV prefab 包> <部件包...> <动作包...> --out <dir>`：去掉 UnityCN 加密，另存为标准 bundle。
  2. 用 [AssetStudioMod](https://github.com/aelurum/AssetStudio) CLI 导出：`AssetStudioModCLI <dir> -m animator --unity-version 2022.3.62f1 --fbx-animation all`。动作是 Humanoid 曲线，要和含 Animator 的 PV prefab 一起加载才会烘焙进 FBX；只加载 mesh 包时导不出动作。
  - 实测 cloth_012、hair_010、head_001 加 `Skill0_34`、`Skill_Block_01/03`、`Personal3` 以及大招 `Skill1`（约 403 帧）都能正确驱动身体、衣服、头发和表情网格。大招镜头 `3C/<ID>/Camera/anim_<ID>@camera_Skill1.anim` 也是独立文件。染色参数在 `MeshRecipe/ast_*.asset` 中（`_SkinColor`、`_MaskColor0x` 等），FBX 不包含这些，材质颜色需要手动还原。
  - 曾试过在 Blender 中按游戏大招镜头渲染成视频；缺少卡通着色、布料物理和特效，效果与游戏差距大，已放弃，相关脚本已移除。
- **拼接 bundle**：多数 default_package `.r` 是几十个 `UnityFS\x00` 段直接拼接而成（平均约 44 段），`UnityPy.load(path)` 只读第一段。`index_bundles.py` 现在会逐段加载（全量 665,304 条容器路径，0 失败），旧版本索引漏掉了大部分资源（例如 head_001）。`python azur_promilia/scripts/extract_part.py <容器路径正则> --out <dir>` 按路径切出单段、去掉加密，另存为标准 bundle；同一路径以增量包为准。`extract_assets.py` / `extract_spine.py` 已改为逐段加载：图片从 98 张增加到 875 张（200 个编号），Spine 从 82 套增加到 85 套（新增 `spi_101007_011`、`pre_hero_101008`、`spi_500371`），读取失败均为 0。新增的资源大多一直在基座里，只是之前没扫到，并非都是本次更新新加的。
- 大招 cut-in Timeline 约 28 个角色都有：`Effect/Battle/Skill/Characters/<ID>/pre_<ID>_skill1_cutin.prefab` + `Playable/pla_<ID>_skill1_cutin.playable`（另有 `_mobile`/`_p1` 变体，以及 `Arts/Effect/Prefab/Timeline/Battle/<ID>/`）。Playable 里是特效挂载轨道和少量 Recorded 曲线（粒子、材质参数），prefab 主要是粒子系统；Unity 粒子和 shader 特效只能在 Unity 中还原。

### Lua 脚本与配置表

- `raw_nostreaming_package` 中的 `.r` 文件：整个文件 XOR 0x40 后，跳过 128 字节头就是标准 Lua 5.3 字节码。`python azur_promilia/scripts/extract_lua.py --unluac <unluac.jar> --java <java>` 解出并反编译，本地 3688 个文件全部成功，输出到 `data/lua/`。另有约 400 个非 Lua 文件，是行为树 JSON 和 protobuf 描述。
- Lua 里的 `configShell/*_shell.lua` 只是字段索引和访问代码。实际数据由 C# `Azur.Gameplay.Core.Table.TableMgr` 读取二进制表，存放位置还没找到。已知字段：`hero_clothing.clothingVideo`/`videoCover`、`soulessence.video`/`cgPath`，剧情视频路径规则是 `Video\Story\ast_video_<storyId>.usm`（`pageVideo.lua`）。播放统一走 CriMana（`C_SoulEssenceMovieHelper.PlaySoulEssenceMovie`）。
- `global-metadata.dat` 已被加密（文件头不是 `AF1BB1FA`），不能直接做 il2cpp dump。

## 运行

```bash
pip install -r requirements.txt
python azur_promilia/scripts/extract_assets.py --game "<AzurPromilia_Game 的路径>"
python -m http.server 8000 --bind 127.0.0.1
```

设置环境变量 `AZUR_PROMILIA_GAME` 后，可先提取角色 UI 图与 Live2D 贴图，再提取成套 Spine 静态资源：

```bash
python azur_promilia/scripts/extract_assets.py --scope both
python azur_promilia/scripts/extract_spine.py --scope both
python -m http.server 8000 --bind 127.0.0.1
```

访问 `http://127.0.0.1:8000/azur_promilia/viewer/`。也可用环境变量 `AZUR_PROMILIA_GAME` 配置路径；两个脚本都支持 `--scope base|incr|both` 和 `--limit N`。`extract_spine.py` 默认扫描所有常见包，也可传 `--packages default_package raw_streaming_package` 或重复传入 `--bundle <name.r>` 缩小范围。全量/范围扫描重建 Spine 清单；仅指定 `--bundle` 时会保留旧清单中的其它条目并更新所选包。输出和清单保存在被 Git 忽略的 `azur_promilia/data/`。

`extract_assets.py` 把画廊用的图片清单写入 `data/manifest.json`（约 300 KB），盘点到的 Live2D / 动画路径引用另存 `data/asset_refs.json`（约 30 MB，只供研究，页面不读）。旧版两者在同一个文件里，下次运行会自动拆开。运行结束时还会为每张图片生成卡片用的 WebP 缩略图（`data/thumbs/paintings/`，增量），预览大图仍读原图；也可单独运行 `python azur_promilia/scripts/gen_thumbs.py [--force]`。

资源版权归游戏方所有，仅供个人研究。不要将提取的资源公开分发。

## 社区参考

- [AzurPromiliaFree 的资源研究文档](https://github.com/yandifei/AzurPromiliaFree/tree/main/docs/%E6%B8%B8%E6%88%8F%E6%96%87%E6%A1%A3)描述 UnityFS 解码及本地文件结构。
- [azurpromilia-downloader](https://github.com/mengdehong/azurpromilia-downloader) 关注客户端下载和官方索引，不提供角色级图鉴。
- [UnityPy](https://github.com/K0lb3/UnityPy) 用于读取本地 UnityFS、Sprite 与纹理。蛮啾签名及密钥与标准 UnityCN 不同；本地样本已验证，但游戏更新后可能改变。

### 角色图鉴 3D 模型（MToon）

- `python azur_promilia/scripts/extract_handbook_models.py --ids 101003`（省略 `--ids` 则导出全部 24 名角色与 4 套已有源资源的换装）从本地 Unity 包导出静态 GLB 到 `data/models/`，更新 `data/model_manifest.json`。导出时会自动调用 `bake_mtoon_models.py`。
- `bake_mtoon_models.py` 把游戏材质里的头发分区色、丝袜 Denier 遮罩、ILM 等一次性烘焙进普通反照率贴图，并写入标准 VRM MToon 扩展 `VRMC_materials_mtoon`（`shadeColorFactor`、`shadingToonyFactor`、`matcapTexture`、`outlineWidthMode` 等）。脚本幂等，也能单独对已有原始 GLB 重跑：`python azur_promilia/scripts/bake_mtoon_models.py`。
- 前端直接使用开源库 [`@pixiv/three-vrm-materials-mtoon`](https://github.com/pixiv/three-vrm) v3.7.0（MIT，已放入 `shared/vendor/three-vrm-materials-mtoon/`）配合官方 `GLTFLoader` 渲染，不再维护自定义着色器。后续只需更新 GLB（带 `VRMC_materials_mtoon` 扩展即可）或重跑导出脚本，无需改网页 shader。
- 现状：图鉴默认「游戏姿势」模式显示游戏内“角色”页的实时 3D 姿势（`<costume>_ui.glb`，见下节）；仅当用户显式点击「3D」时才显示静态绑定姿态（T 姿态）模型。图鉴中的「2D 动态」使用 Spine 4.2，「2D 立绘」为静态原画；缺少对应 GLB 或立绘的角色/换装（如 `109002 p1`、尚未核对 UI 姿势的角色）会自动回退到 2D。

#### 游戏“角色”页 UI 姿势与武器挂接

- 游戏内角色详情页不是 2D 立绘，而是 Unity 实时 3D Timeline 场景：`moduleHeroShow.lua` 读取 clothing 配置的 `uiperform`（Timeline 路径）与 `uibackground`（3D UI 场景路径，如 `NeutralField_Ui` / `Highelf_Ui` / `ChaluluHouse_Ui`），调用 `HeroTimelineModule:InitHeroTimeline(path, scenePath, state, ...)`；Detail 状态先播 `UIDetail_Start` 再切 `UIDetail` 循环（60fps：`109002` 为 4.9167s / 2.65s，`112001` 为 4.367s / 2.0s）。
- `timeline_UIDetail.playable` 与 `timeline_UIDetail_Start.playable` 均只有 4 条轨道：Control Track（相机）、唯一的 `Animator_1`（`AvatarAnimPlayable`）、空的 vfx 子轨道组、Audio（Start 带 `Play_SFX_IdleShow_109002_DStart`）；没有 IK / 属性轨道。Addon prefab 只含相机与 `dynamicBindDatas`，没有 `TimelineHeroAddition`。
- `replaceAnimationByHero` 的组装顺序：先加入 `playableAsset.clips` 基础 clip；对 `partList` 每个部件调用 `C_CustomAniIndexer:GetAniClipPath(partName, numStr, aniName, nil, true)` 加入部件 clip 并清掉对应的 `additionAnimClipNames[part]`；其余 `TimelineHeroAddition` clip 再加入；主线主角追加脸部 clip；最后写回 `playableAsset.clips = replaceClips`。另外会先取第一个 `_cloth_` 部件名调用 `C_OffsetAniIndexer:GetOffsetByName(name)`，存在时赋给 `track.m_OffsetClip`。
- `azur_promilia/scripts/ui_pose.py` 解码 `AnimationClip` 的 muscle clip（`m_StreamedClip` / `m_DenseClip` / `m_ConstantClip` + `m_ClipBindingConstant.genericBindings`），按 CRC32 的 Transform 路径匹配到 FBX 部件骨架，以 `骨骼世界矩阵 × mesh.m_BindPose` 做 LBS；零权重网格（眼睛/眉毛等）整体跟随第一根骨骼。与导出器一致做 X 镜像、三角形绕序翻转与 UV V 翻转。
- `python azur_promilia/scripts/extract_handbook_models.py --pose --ids 109002 112001` 生成 `data/models/<id>/default_ui.glb` 并在 `data/model_manifest.json` 与绑定姿态条目并存（`pose:"ui"`、`uiAnimation`、`uiClip`、`uiYaw`、`weapon`；绑定姿态条目保持 `pose:"bind"`）。角色与武器配置集中在脚本的 `UI_POSE_CONFIGS`。`--pose` 只处理已逐项核对过的角色；缺 clip/骨架/武器时记录日志并跳过，前端回退 2D。
- 已核对姿势（`t=0`，与实机截图逐项对照）：
  - `109002` 夏儿：`UIclothing_show_weapon_idle` t=0（不是 `UIDetail`——`UIDetail`/`UIDetail_Start` 整段双臂下垂、枪在身侧），同时叠加武器 `UIclothing_show_weapon_idle` clip t=0。右手曲肘抬到肩侧握枪杆、枪尖细端朝左上、宽大白色枪刃斜向右下，与装扮页（同姿势全身）及角色页（右前方近景）一致；模型正面 yaw≈0.0。
  - `112001` 姬瑟贝露：`UIDetail` t=0 叠手站姿，与角色页截图一致；`UIDetail` 把角色整体旋转约 90°（绑定姿态正面 yaw≈0.1），游戏正面视角 yaw≈1.67。
  - 其余 22 名角色在 bundle 索引中也有 `anim_<id>@UIDetail.anim`，但部件 clip、骨架与正面朝向尚未逐个核对，暂未烘焙 `_ui.glb`。
- 109002 武器挂接：绑定表 `[assets]/weapon_battle_10900201/weapon_battle_10900201_R` → actor `[assets]/pre_1_04_109002/pre_1_04_109002` 节点 `Global/Hips/LowerBack/Spine/Spine1/RightShoulder/RightArm/RightForeArm/RightHand/RightHandWeapon`（scriptType 4，useProxy 1）。武器 prefab `pre_weapon_battle_10900201`（base `tfnlgrt91binbbberwps8q.r` part 37）根节点与 `Global` 均为单位变换，直接跟随 `RightHandWeapon`。
- 武器资源：网格 `mesh_weapon_battle_10900201_lod0`（`ip0nj7jcjszn2rkujcby7w.r` part 9；4226 顶点、4754 三角形、1 骨、bindpose 单位阵，含 `MainA01` 上的飘带/雪片部件；bounds x ±0.196、y ±0.197、z -0.644..2.169）；材质 `mat_weapon_battle_10900201_lod0`（`jgqhnf8dlzmdmvokrhgkrq.r` part 3，pathID `2228857903238336993`），shader 为 `Lens Render Pipeline/Character/Weapon`（导出器映射为 `cloth`，`keywords=['_ADD_MATCAP_ON']`），`_DiffuseMap` pathID `-7802441227197672781`（白/金/青蓝枪刃贴图，`7dtjtc3tqcagpgjtfxguig.r` part 0）、`_ILMMap` pathID `5343104467755201339`（同包 part 1）、`_NormalMap`（`xykhwpd8jsecol5h1570mw.r` part 0），均 2048×2048；材质还引用 `_AddMatcapMap` / `_ColorRamp` / `_MetalMatcap`。
- 武器动画：`ip0nj7jcjszn2rkujcby7w.r` part 8 有 15 个 `anim_weapon_battle_10900201@*.anim`（含 `UIclothing_show_weapon_idle`、`UIDetail`、`UIDetail_Start`、`UIEquip` 等，及无前缀重名版本），每个约 57 条曲线、绑定 19 个 Transform（`Global`、`Global/MainA01` 及 Snow/Ribbon 飘带节点）。导出时把字符的 `RightHandWeapon` 世界矩阵与武器 clip 的 `Global` 节点局部变换相乘，在 Unity 坐标系里直接变换武器网格，再统一走 X 镜像与 `convert_glb_file`；必须在 MToon 转换前写入（`convert_glb_file` 会重排二进制缓冲，不能在转换后的 GLB 上覆写顶点）。
- 109002 骨骼探针：`pre_1_04_109002.prefab` 的 IK MonoBehaviour（pathID `-1884018990015631936`，script `-6939849676414310312`）含 `trams`/`tramsPath`（Head、双眼、vfx_central、vfx_head、HipsWeapon、LeftHandWeapon、RightHandWeapon 等 10 个挂点），`ikTargets` 为空；角色主 MB 的 `data.modelControl` 指向该 IK 组件；prefab `avatarPartMap` 只有 4 个部件（`1_04_cloth_018`、`1_04_hair_031`、`1_04_head_032`、`1_04_shadowproxy_109002`），没有盾牌资源。IK 初始权重为 0、Timeline 没有 IK 轨道，原生代码是否会在运行时激活 IK 尚未完全确认（`110002` FullBodyIK 的 effector 权重与目标点需结合 `modelControl` 再核对）。
- `109002 p1` 换装另有武器变体 `weapon_battle_10900201_p1`（prefab `tfnlgrt91binbbberwps8q.r` part 38；lod0 mesh pathID `550130839624385360` 在 `ip0nj7jcjszn2rkujcby7w.r` part 10，4651 顶点 19 bindposes，bounds x ±0.31、y -0.16..0.21、z -0.5..2.03；材质 pathID `-6765897509530987259` 在同包 part 5，贴图在 `j0gfypwcoaqwur8yciwg.r` / `zdns8hrkzhijqbcqo3ua.r` / `zlejlcejvxbo5lywkefa.r`）。p1 当前仍回退 2D。
- 后续目标（暂不阻塞）：游戏角色页是完整 3D UI 场景（`clothing.uibackground`），网页目前只有透明底舞台，背景未还原；实机色彩/后处理与参考图仍有差距；当前只烘焙 `t=0` 静态姿势，实时呼吸/飘带动画未播放；其余角色与换装的 UI 姿势、正面 yaw 与部件 clip 待逐一核对；`109002` clip 有 29 条路径哈希（202 个唯一 Transform 路径中）在 FBX 骨骼中未匹配，`112001` 尚未统计；全量烘焙约 1.5 小时，需先做缓存与按需生成；p1 换装与 p1 武器尚未导出。

当前 85 套完整 Spine 资源可在画廊中逐套播放；页面会按完整角色编号或资源名显示。875 张普通图片资源仍包含 UI 图标与界面裁切图，不应误认为完整角色立绘。Cubism 模型与动作、以及 3D 模型各需独立恢复管线。
