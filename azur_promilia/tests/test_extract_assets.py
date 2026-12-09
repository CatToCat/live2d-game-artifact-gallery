import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import extract_assets as extract


class ExtractionTests(unittest.TestCase):
    def test_classify_character_art(self):
        self.assertEqual(extract.classify("Assets/Arts/UI/Icon/HeroHeadBig/tex_hero_head_big_112001.png"), "112001")
        self.assertEqual(extract.classify("Assets/UI/tex_icon_hero_l_101006.png"), "101006")
        self.assertIsNone(extract.classify("Assets/Arts/Live2d/104001/tex_01.png"))
        self.assertIsNone(extract.classify("Assets/UI/tex_icon_hero_l_101006.prefab"))

    def test_invalid_game_does_not_create_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "output"
            with self.assertRaises(SystemExit):
                extract.main(["--game", str(Path(temp) / "missing"), "--output", str(output)])
            self.assertFalse(output.exists())

    def test_game_output_overlap_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(SystemExit):
                extract.main(["--game", temp, "--output", str(Path(temp) / "output")])

    def test_non_unity_file_skipped(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "sample.r"
            path.write_bytes(b"not a bundle")
            with mock.patch.object(extract.UnityPy, "load") as load:
                self.assertEqual(extract.extract_bundle(path, Path(temp)), ([], {"live2d": [], "animations": []}))
                load.assert_not_called()


if __name__ == "__main__":
    unittest.main()
