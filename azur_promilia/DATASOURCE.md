# 蓝色星原：旅谣资源研究

## 本地验证

- 游戏目录是 `AzurPromilia_Game`，不是启动器版本目录 `1.0.2.2`。基座在 `AzurPromilia_Data/StreamingAssets/.res/default_package`，更新包在 `AzurPromilia_Data/.res/default_package/BundleFiles`。
- 本机基座约 9258 个、更新包约 965 个 `.r` 文件。两处各抽样的 UnityFS 文件可用 UnityPy 1.25.2 解码，实际使用的 fallback 为 `2022.3.62f3`。文件头的版本字符串为空，不应据此推断所有客户端版本相同。
- 已观察到 `Assets/Arts/Live2d/SoulEssence/` 的 Cubism 贴图、prefab 和 controller，不能将单张贴图视为完整 Live2D 模型；角色 3D 资源也存在。两种动画的导出和播放均**尚未完成**。
- 对更新包 default_package（约 965 个包）和基座 default_package（约 9258 个包）做过一次只读类型/路径盘点：共见 38 条路径含 `Live2d`/`Cubism`（含通用 shader，不代表 38 个角色模型），3954 个包含 `AnimationClip` 类型，1540 个包含 `Mesh`。这些是包级候选数，不是角色资源数或完整覆盖率。`HeroHeadBig` 目录在两个版本里都发现 `112001` 图标路径。
- 首轮安全筛选全量提取 6 张图片、0 个读取失败。这 6 张都是头像/图标或时装小图，不是完整人物立绘；当前分类器有意保持保守。下一步先盘点路径命名，再扩充过滤条件。
- 已确认的 Live2D 样例：角色 `104001` 的贴图在 `d4wskrr3jzu2fzanzafyg.r`，模型 prefab/asset/controller 在 `fmthhnnrepgdjzfkj9zfw.r`。模型有大量 MeshFilter/MeshRenderer/MonoBehaviour 组件；要还原 Web 模型还需解析依赖、Cubism 数据和动作格式。
- 默认只扫描 `default_package`。`raw_streaming_package` 中有音频等非 UnityFS 文件，不应把它们全部当作 AssetBundle。当前清单格式尚未解析，无法确定所有依赖或更新覆盖关系，提取结果不是完整性保证。
- 当前脚本按容器路径筛选角色头像、部分立绘和时装图，并通过容器指针提取 Sprite 或 Texture2D；依赖位于其他包时可能无法渲染，会显示错误。基座先扫描、更新包后扫描，相同资源路径以后者为准，但不能保证排除旧版独有路径。
- 早期全量扫描曾把整个 bundle 的贴图误放入每条匹配路径下；当前实现改为解析容器指针并优先 Sprite，但仍需继续验证。

## 运行

```bash
pip install -r requirements.txt
python azur_promilia/scripts/extract_assets.py --game "G:/Game/AzurPromilia/AzurPromilia_Game"
python -m http.server 8000
```

访问 `http://127.0.0.1:8000/azur_promilia/viewer/`。也可用环境变量 `AZUR_PROMILIA_GAME` 配置路径；`--scope base|incr|both` 指定范围，`--limit N` 对每个目录只扫描前 N 个包供调试。输出和清单保存在 `azur_promilia/data/`，已排除 Git 跟踪。扫描可能耗时较长；已有清单会被合并而非清空。

资源版权归游戏方所有，仅供个人研究。不要将提取的资源公开分发。

## 社区参考

- [AzurPromiliaFree 的资源研究文档](https://github.com/yandifei/AzurPromiliaFree/tree/main/docs/%E6%B8%B8%E6%88%8F%E6%96%87%E6%A1%A3)描述 UnityFS 解码及本地文件结构。
- [azurpromilia-downloader](https://github.com/mengdehong/azurpromilia-downloader) 关注客户端下载和官方索引，不提供角色级图鉴。
- [UnityPy](https://github.com/K0lb3/UnityPy) 用于读取本地 UnityFS、Sprite 与纹理。蛮啾签名及密钥与标准 UnityCN 不同；本地样本已验证，但游戏更新后可能改变。

后续需先验证清单和跨包依赖、定位完整 Cubism 模型及动作、还原 model3.json 并在浏览器实测；3D 则需要独立的模型与动画导出管线。
