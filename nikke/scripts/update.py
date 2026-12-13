"""一键自动更新 NIKKE 资源：
1. 从 Nikke-db CDN 抓取最新 Spine 资源（支持断点续传）
2. 扫描并生成查看器清单 nikke_manifest.json
3. 同步数量到 index.html 与 README.md
"""
import os
import sys
import subprocess

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def main(new_only=False, scan_existing=False):
    print("=" * 50)
    print("NIKKE（胜利女神）资源自动更新")
    print("=" * 50)

    # 1. 抓取资源
    print("\n[1/2] 从 CDN 拉取/更新 Spine 资源...")
    fetch_cmd = [PY, os.path.join(SCRIPTS, "fetch_nikke.py")]
    if new_only:
        fetch_cmd.append("--new-only")
    if scan_existing:
        fetch_cmd.extend(["--scan-existing", "--only-missing"])
    subprocess.check_call(fetch_cmd)

    # 2. 生成 manifest 并同步计数
    print("\n[2/2] 生成清单与同步计数...")
    gen_cmd = [PY, os.path.join(SCRIPTS, "gen_nikke_manifest.py")]
    subprocess.check_call(gen_cmd)

    print("\nNIKKE 资源更新完成。")


if __name__ == "__main__":
    main(new_only="--new-only" in sys.argv, scan_existing="--scan-existing" in sys.argv)
