"""Azur Promilia 本地资源路径。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
GAME_ROOT = Path(os.environ.get("AZUR_PROMILIA_GAME", "G:/Game/AzurPromilia/AzurPromilia_Game"))
UNITY_FALLBACK_VERSION = "2022.3.62f3"

def bundle_dirs(game_root=GAME_ROOT, package="default_package"):
    data = game_root / "AzurPromilia_Data"
    return {
        "base": data / "StreamingAssets" / ".res" / package,
        "incr": data / ".res" / package / "BundleFiles",
    }
