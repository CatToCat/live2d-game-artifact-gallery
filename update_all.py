"""一键更新所有三个游戏资源（碧蓝航线、NIKKE、蓝色星原：旅谣）。

用法:
    python update_all.py            # 更新三个游戏的资源
    python update_all.py --push     # 更新并自动提交与推送（使用 gh/git CatToCat 账号）
    python update_all.py --full     # 全量更新模式

退出码:
    0  全部成功（或推送阶段没有新变更）
    1  至少一个游戏更新失败，或 commit/push 失败
"""
import os
import sys
import subprocess
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable

# 让子进程和自身输出统一为 UTF-8，避免自动化日志出现乱码。
ENV = os.environ.copy()
ENV["PYTHONIOENCODING"] = "utf-8"
ENV["GIT_TERMINAL_PROMPT"] = "0"
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def run_cmd(cmd, desc):
    print(f"\n{'='*20} {desc} {'='*20}", flush=True)
    try:
        res = subprocess.run(cmd, cwd=ROOT, env=ENV)
    except Exception as e:
        print(f"[失败] {desc} 无法执行: {e}", flush=True)
        return False
    if res.returncode != 0:
        print(f"[失败] {desc} 返回码异常: {res.returncode}", flush=True)
        return False
    return True


def run_git(args, timeout=120):
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def gh_cattocat_active():
    """当前活跃的 gh 账号是否为 CatToCat。"""
    try:
        res = subprocess.run(
            ["gh", "auth", "status", "--active"],
            env=ENV,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        out = (res.stdout or "") + (res.stderr or "")
        return "account CatToCat" in out and "Active account: true" in out
    except Exception:
        return False


def ensure_gh_cattocat():
    """确保 gh cli 使用 CatToCat 账号。"""
    if gh_cattocat_active():
        print("gh CLI 当前处于 CatToCat 活跃账号。")
        return True
    print("切换 gh CLI 账号到 CatToCat...")
    try:
        subprocess.run(
            ["gh", "auth", "switch", "--user", "CatToCat"],
            env=ENV,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except Exception as e:
        print(f"[提示] gh 账号切换失败: {e}")
        return False
    if gh_cattocat_active():
        print("gh CLI 已切换到 CatToCat。")
        return True
    print("[提示] 无法确认 gh CLI 活跃账号为 CatToCat，仍会尝试推送。")
    return False


def git_dirty_paths():
    """返回当前工作区所有未提交/未跟踪的文件路径集合。"""
    res = subprocess.run(
        ["git", "status", "--porcelain", "-z", "--untracked-files=all"],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
    )
    paths = set()
    entries = res.stdout.split(b"\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if not entry:
            continue
        status = entry[:2].decode("ascii", "replace")
        paths.add(entry[3:].decode("utf-8", "replace"))
        if "R" in status or "C" in status:
            # 重命名/复制条目后面跟一个原始路径
            if i < len(entries) and entries[i]:
                paths.add(entries[i].decode("utf-8", "replace"))
                i += 1
    return paths


# 自动更新脚本会改写的资源清单/生成文件。只自动提交这些路径，
# 避免把仓库里其他手工开发中的改动（如 azur_promilia、shared 等）一并提交。
AUTO_COMMIT_PATHS = [
    "azur_lane/config/hashes",
    "azur_lane/config/cfg_json/ship_skin_template.json",
    "azur_lane/viewer/manifest.json",
    "azur_lane/viewer/dorm3d_manifest.json",
    "azur_lane/viewer/handbook.json",
    "azur_lane/viewer/handbook",
    "azur_lane/viewer/l2d_touch",
    "nikke/viewer/nikke_manifest.json",
    "nikke/viewer/nikke_handbook.json",
    "nikke/viewer/voices",
    "nikke/MISSING_BURST.md",
    "index.html",
    "README.md",
]


def _is_auto_commit_path(path):
    norm = path.replace("\\", "/")
    return any(norm == p or norm.startswith(p.rstrip("/") + "/") for p in AUTO_COMMIT_PATHS)


def commit_and_push():
    """只提交自动更新管理的文件，推送到当前分支。"""
    ensure_gh_cattocat()

    dirty = git_dirty_paths()
    new_paths = sorted(p for p in dirty if _is_auto_commit_path(p))
    skipped = sorted(p for p in dirty if not _is_auto_commit_path(p))

    if skipped:
        print("\n以下变更不在自动提交范围内，本次保持原样不提交：")
        for p in skipped:
            print(f"  - {p}")

    if not new_paths:
        print("\n没有检测到自动更新产生的资源变更，无需 commit & push。")
        return True

    print(f"\n检测到 {len(new_paths)} 项资源更新变更，准备提交：")
    for p in new_paths:
        print(f"  + {p}")

    add_res = run_git(["add", "-A", "--", *new_paths])
    if add_res.returncode != 0:
        print(f"[错误] git add 失败: {(add_res.stderr or add_res.stdout).strip()}")
        return False

    staged = run_git(["diff", "--cached", "--quiet"])
    if staged.returncode == 0:
        print("暂存区没有可提交的变更。")
        return True
    if staged.returncode not in (0, 1):
        print(f"[错误] 检查暂存区失败: {(staged.stderr or staged.stdout).strip()}")
        return False

    today = datetime.now().strftime("%Y-%m-%d")
    commit_msg = f"chore(assets): weekly auto-update game assets ({today})"
    c_res = subprocess.run(
        ["git", "commit", "-m", commit_msg],
        cwd=ROOT,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if c_res.returncode != 0:
        print(f"[错误] git commit 失败: {(c_res.stderr or c_res.stdout).strip()}")
        return False
    print(f"已提交: {commit_msg}")

    branch_res = run_git(["rev-parse", "--abbrev-ref", "HEAD"])
    branch = (branch_res.stdout or "").strip()
    if branch_res.returncode != 0 or not branch or branch == "HEAD":
        print("[错误] 当前不在任何本地分支上，无法推送。")
        return False

    print(f"正在推送当前分支 {branch} 到 origin ...")
    try:
        p_res = subprocess.run(
            ["git", "push", "-u", "origin", "HEAD"],
            cwd=ROOT,
            env=ENV,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
    except subprocess.TimeoutExpired:
        print("[错误] git push 超时。")
        return False
    if p_res.returncode != 0:
        print(f"[错误] 推送失败: {(p_res.stderr or p_res.stdout).strip()}")
        return False
    print(f"推送成功！分支: origin/{branch}")
    return True


def main():
    full = "--full" in sys.argv
    push = "--push" in sys.argv

    print("=" * 60)
    print(f"开始更新三个游戏资源 [{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}]")
    print("=" * 60)

    results = []

    # 1. 碧蓝航线
    azur_cmd = [PY, os.path.join(ROOT, "azur_lane", "scripts", "update.py")]
    if full:
        azur_cmd.append("--full")
    results.append(("碧蓝航线", run_cmd(azur_cmd, "1/3 碧蓝航线资源更新")))

    # 2. 胜利女神：NIKKE
    nikke_cmd = [PY, os.path.join(ROOT, "nikke", "scripts", "update.py")]
    results.append(("NIKKE", run_cmd(nikke_cmd, "2/3 NIKKE 资源更新")))

    # 3. 蓝色星原：旅谣
    promilia_cmd = [PY, os.path.join(ROOT, "azur_promilia", "scripts", "update.py")]
    if full:
        promilia_cmd.append("--full")
    results.append(("蓝色星原：旅谣", run_cmd(promilia_cmd, "3/3 蓝色星原：旅谣资源更新")))

    push_ok = True
    if push:
        print("\n" + "=" * 60)
        print("提交并推送本次更新")
        print("=" * 60)
        push_ok = commit_and_push()

    all_ok = all(ok for _, ok in results) and push_ok

    print("\n" + "=" * 60)
    print("本周更新结果汇总")
    print("=" * 60)
    for name, ok in results:
        print(f"  [{'成功' if ok else '失败'}] {name}")
    if push:
        print(f"  [{'成功' if push_ok else '失败'}] Git 提交与推送")
    print("整体结果:", "全部成功" if all_ok else "存在失败项，请查看上方日志")
    print("=" * 60)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
