"""一键更新 NIKKE 资源：
1. 从 Nikke-db CDN 增量拉取 Spine 资源（含索引外的已有角色补漏）
2. 生成查看器清单 nikke_manifest.json，并同步数量到 index.html 与 README.md
3. 生成角色图鉴数据与语音（已缓存的角色语音不会重复请求）
"""
import os
import sys
import subprocess

SCRIPTS = os.path.dirname(os.path.abspath(__file__))


def run(script, *args):
    subprocess.check_call([sys.executable, os.path.join(SCRIPTS, script), *args])


def main():
    print("=" * 50)
    print("NIKKE（胜利女神）资源自动更新")
    print("=" * 50)
    print("\n[1/3] 从 CDN 拉取/更新 Spine 资源...")
    run("fetch_nikke.py")
    print("\n[2/3] 生成清单与同步计数...")
    run("gen_nikke_manifest.py")
    print("\n[3/3] 生成角色图鉴与语音...")
    run("gen_nikke_handbook.py")
    run("gen_nikke_voices.py")
    print("\nNIKKE 资源更新完成。")


if __name__ == "__main__":
    main()
