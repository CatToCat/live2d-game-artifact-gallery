"""一键自动更新蓝色星原：旅谣资源：
1. 检测游戏目录（--game / 环境变量 AZUR_PROMILIA_GAME / 默认安装路径）
2. 提取角色图片、Live2D贴图等（extract_assets.py）
3. 提取 Spine 动画（extract_spine.py）
4. 输出更新摘要
"""
import os
import sys
import subprocess
from pathlib import Path

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

DEFAULT_GAME_PATHS = [
    Path(r"Y:\4.Game\AzurPromilia\AzurPromilia_Game"),
    Path(r"D:\AzurPromilia\AzurPromilia_Game"),
    Path(r"C:\AzurPromilia\AzurPromilia_Game"),
]


def find_game_path(custom_game=None):
    if custom_game and os.path.exists(custom_game):
        return Path(custom_game)
    env_game = os.environ.get("AZUR_PROMILIA_GAME")
    if env_game and os.path.exists(env_game):
        return Path(env_game)
    for p in DEFAULT_GAME_PATHS:
        if p.exists():
            return p
    return None


def main(game_path=None, full=False):
    print("=" * 50)
    print("蓝色星原：旅谣资源更新")
    print("=" * 50)

    game = find_game_path(game_path)
    if not game:
        print("未检测到本地 AzurPromilia_Game 游戏目录，跳过提取。")
        print("（如已安装，请通过 --game 或设置环境变量 AZUR_PROMILIA_GAME 指定）")
        return

    print(f"使用游戏目录: {game}")
    scope = "both" if full else "incr"

    # 1. 提取角色图片与 UI 图
    print(f"\n[1/2] 提取角色图片与 UI (scope={scope})...")
    assets_cmd = [PY, os.path.join(SCRIPTS, "extract_assets.py"), "--game", str(game), "--scope", scope]
    subprocess.check_call(assets_cmd)

    # 2. 提取 Spine
    print(f"\n[2/2] 提取 Spine 动画 (scope={scope})...")
    spine_cmd = [PY, os.path.join(SCRIPTS, "extract_spine.py"), "--game", str(game), "--scope", scope]
    if full:
        spine_cmd.append("--reset")
    subprocess.check_call(spine_cmd)

    print("\n蓝色星原：旅谣资源更新完成。")


if __name__ == "__main__":
    game_arg = None
    full_arg = "--full" in sys.argv
    for i, a in enumerate(sys.argv):
        if a == "--game" and i + 1 < len(sys.argv):
            game_arg = sys.argv[i + 1]
    main(game_path=game_arg, full=full_arg)
