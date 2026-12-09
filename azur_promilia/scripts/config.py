"""Azur Promilia 本地资源路径。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
_game_root = os.environ.get("AZUR_PROMILIA_GAME")
GAME_ROOT = Path(_game_root) if _game_root else None
UNITY_FALLBACK_VERSION = "2022.3.62f3"

def bundle_dirs(game_root, package="default_package"):
    data = game_root / "AzurPromilia_Data"
    return {
        "base": data / "StreamingAssets" / ".res" / package,
        "incr": data / ".res" / package / "BundleFiles",
    }
