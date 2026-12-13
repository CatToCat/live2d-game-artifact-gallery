"""一键更新所有三个游戏资源（碧蓝航线、NIKKE、蓝色星原：旅谣）。

用法:
    python update_all.py            # 更新三个游戏的资源
    python update_all.py --push     # 更新并自动提交与推送（使用 gh/git CatToCat 账号）
    python update_all.py --full     # 全量更新模式
"""
import os
import sys
import subprocess
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def run_cmd(cmd, desc):
    print(f"\n{'='*20} {desc} {'='*20}", flush=True)
    res = subprocess.run(cmd, cwd=ROOT)
    if res.returncode != 0:
        print(f"[警告] {desc} 执行返回码异常: {res.returncode}", flush=True)
    return res.returncode == 0


def ensure_gh_cattocat():
    """确保 gh cli 使用 CatToCat 账号。"""
    try:
        out = subprocess.check_output(["gh", "auth", "status"], stderr=subprocess.STDOUT, text=True, errors="ignore")
        if "Logged in to github.com account CatToCat" in out and "Active account: true" in out:
            print("gh CLI 当前处于 CatToCat 活跃账号。")
            return True
        print("切换 gh CLI 账号到 CatToCat...")
        subprocess.run(["gh", "auth", "switch", "--user", "CatToCat"], check=False)
        return True
    except Exception as e:
        print(f"[提示] gh 账号检查/切换跳过: {e}")
        return False


def commit_and_push():
    """检查 git 变更并提交推送。"""
    ensure_gh_cattocat()
    res = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=ROOT)
    changes = [line for line in res.stdout.splitlines() if line.strip()]
    if not changes:
        print("\n没有检测到文件变更，无需 commit & push。")
        return

    print(f"\n检测到 {len(changes)} 项文件变更，准备提交...")
    # 暂存所有已跟踪/相关更新文件
    subprocess.run(["git", "add", "azur_lane/", "nikke/", "azur_promilia/", "index.html", "README.md", "update_all.py"], cwd=ROOT, check=False)

    today = datetime.now().strftime("%Y-%m-%d")
    commit_msg = f"chore(assets): weekly auto-update game assets ({today})"
    c_res = subprocess.run(["git", "commit", "-m", commit_msg], cwd=ROOT)
    if c_res.returncode == 0:
        print(f"已提交: {commit_msg}")
        print("正在推送到远程仓库...")
        p_res = subprocess.run(["git", "push", "origin", "main"], cwd=ROOT)
        if p_res.returncode == 0:
            print("推送成功！")
        else:
            print("[错误] 推送失败，请检查网络或认证。")
    else:
        print("[提示] 无新提交内容。")


def main():
    full = "--full" in sys.argv
    push = "--push" in sys.argv

    print("=" * 60)
    print(f"开始更新三个游戏资源 [{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}]")
    print("=" * 60)

    # 1. 碧蓝航线
    azur_cmd = [PY, os.path.join(ROOT, "azur_lane", "scripts", "update.py")]
    if full:
        azur_cmd.append("--full")
    run_cmd(azur_cmd, "1/3 碧蓝航线资源更新")

    # 2. 胜利女神：NIKKE
    nikke_cmd = [PY, os.path.join(ROOT, "nikke", "scripts", "update.py")]
    run_cmd(nikke_cmd, "2/3 NIKKE 资源更新")

    # 3. 蓝色星原：旅谣
    promilia_cmd = [PY, os.path.join(ROOT, "azur_promilia", "scripts", "update.py")]
    if full:
        promilia_cmd.append("--full")
    run_cmd(promilia_cmd, "3/3 蓝色星原：旅谣资源更新")

    print("\n" + "=" * 60)
    print("所有游戏资源更新完成！")
    print("=" * 60)

    if push:
        commit_and_push()


if __name__ == "__main__":
    main()
