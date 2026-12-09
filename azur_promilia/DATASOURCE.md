# 蓝色星原：旅谣资源研究

## 本地验证

- 游戏目录是 `AzurPromilia_Game`，不是启动器版本目录 `1.0.2.2`。基座在 `AzurPromilia_Data/StreamingAssets/.res/default_package`，更新包在 `AzurPromilia_Data/.res/default_package/BundleFiles`。
- 本机基座约 9258 个、更新包约 965 个 `.r` 文件。两处各抽样的 UnityFS 文件可用 UnityPy 1.25.2 解码，实际使用的 fallback 为 `2022.3.62f3`。文件头的版本字符串为空，不应据此推断所有客户端版本相同。
- 已观察到 `Assets/Arts/Live2d/SoulEssence/` 的 Cubism 贴图、prefab 和 controller，不能将单张贴图视为完整模型；角色 3D 资源也存在。另确认了 Spine 4.2.20 动态角色资源，因此社区所称“Live2D”不一定就是 Cubism。
- 对更新包 default_package（约 965 个包）和基座 default_package（约 9258 个包）做过一次只读类型/路径盘点：共见 38 条路径含 `Live2d`/`Cubism`（含通用 shader，不代表 38 个角色模型），3954 个包含 `AnimationClip` 类型，1540 个包含 `Mesh`。这些是包级候选数，不是角色资源数或完整覆盖率。`HeroHeadBig` 目录在两个版本里都发现 `112001` 图标路径。
- 首轮筛选提取 6 张；扩充 HeroGrade、HeroGet、GachaHero 和魂粹选中图路径后，第二轮全量扫描得到 28 张图片、0 个包读取失败。这些仍包括头像、UI 角色图与时装图，不等同于 28 张完整人物立绘。
- 已确认的 Cubism 样例：角色 `104001` 的贴图在 `d4wskrr3jzu2fzanzafyg.r`，模型 prefab/asset/controller 在 `fmthhnnrepgdjzfkj9zfw.r`。模型有大量 MeshFilter/MeshRenderer/MonoBehaviour 组件；要还原 Web 模型还需解析依赖、Cubism 数据和动作格式。
- 已验证 Spine 提取样例：基座 `0llc6jz6yzun99zzaemsqw.r` 中 `112001` 有 `.skel`（Spine 4.2.20）、atlas 和两个 Texture2D 页面；增量 `8laljoljf1hpytce93o7va.r` 中 `107003` 的骨骼、atlas、图片作为非容器对象存放，也能成套提取。运行 `python azur_promilia/scripts/extract_spine.py --scope both` 可尝试扫描 default_package；通过 `--bundle <文件名>` 可定向验证。完整结果写入被 Git 忽略的 `data/spine/` 和 `data/spine_manifest.json`。
- 当前页面展示 Spine atlas 页静态预览；这些是拆分贴图，不是可读立绘。已核验的原始 atlas 声明 4096 页面、实际图片 2048；兼容 Spine 4.2 的官方 Player 冒烟测试可直接使用原 atlas 和原图渲染。按你的选择，动画播放暂不接入 Spine Runtime，静态预览先保留。
- 默认只扫描 `default_package`。`raw_streaming_package` 中有音频等非 UnityFS 文件，不应把它们全部当作 AssetBundle。当前清单格式尚未解析，无法确定所有依赖或更新覆盖关系，提取结果不是完整性保证。
- 当前脚本按容器路径筛选角色头像、部分立绘和时装图，并通过容器指针提取 Sprite 或 Texture2D；依赖位于其他包时可能无法渲染，会显示错误。基座先扫描、更新包后扫描，相同资源路径以后者为准，但不能保证排除旧版独有路径。
- 早期全量扫描曾把整个 bundle 的贴图误放入每条匹配路径下；当前实现改为解析容器指针并优先 Sprite，但仍需继续验证。

## 运行

```bash
pip install -r requirements.txt
python azur_promilia/scripts/extract_assets.py --game "G:/Game/AzurPromilia/AzurPromilia_Game"
python -m http.server 8000
```

先提取角色 UI 图与 Live2D 贴图，再提取成套 Spine 静态资源：

```bash
python azur_promilia/scripts/extract_assets.py --scope both
python azur_promilia/scripts/extract_spine.py --scope both
python -m http.server 8000
```

访问 `http://127.0.0.1:8000/azur_promilia/viewer/`。也可用环境变量 `AZUR_PROMILIA_GAME` 配置路径；两个脚本都支持 `--scope base|incr|both` 和 `--limit N`。`extract_spine.py --bundle <name.r>` 可定向导出指定包。输出和清单保存在被 Git 忽略的 `azur_promilia/data/`；已有清单会合并，必要时可先手动清空输出目录再做完整重建。

资源版权归游戏方所有，仅供个人研究。不要将提取的资源公开分发。

## 社区参考

- [AzurPromiliaFree 的资源研究文档](https://github.com/yandifei/AzurPromiliaFree/tree/main/docs/%E6%B8%B8%E6%88%8F%E6%96%87%E6%A1%A3)描述 UnityFS 解码及本地文件结构。
- [azurpromilia-downloader](https://github.com/mengdehong/azurpromilia-downloader) 关注客户端下载和官方索引，不提供角色级图鉴。
- [UnityPy](https://github.com/K0lb3/UnityPy) 用于读取本地 UnityFS、Sprite 与纹理。蛮啾签名及密钥与标准 UnityCN 不同；本地样本已验证，但游戏更新后可能改变。

后续需解析 package manifest / 跨包依赖，系统性扫描 Spine 4.2 资源并实现运行时展示（先确认 Spine Runtime 许可证）；Cubism 模型与动作、以及 3D 模型各需独立恢复管线。
