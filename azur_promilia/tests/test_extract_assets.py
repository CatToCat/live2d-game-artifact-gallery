import contextlib
import importlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import extract_assets as extract
import extract_spine as spine
import config


class ExtractionTests(unittest.TestCase):
    def test_game_root_configuration(self):
        try:
            with mock.patch.dict(os.environ, {}, clear=True):
                importlib.reload(config)
                self.assertIsNone(config.GAME_ROOT)
            with mock.patch.dict(os.environ, {"AZUR_PROMILIA_GAME": "example-game"}):
                importlib.reload(config)
                self.assertEqual(config.GAME_ROOT, Path("example-game"))
        finally:
            importlib.reload(config)

    def test_missing_game_configuration_reports_argparse_error(self):
        with mock.patch.object(config, "GAME_ROOT", None):
            for module in (extract, spine):
                with self.subTest(script=module.__name__):
                    stderr = io.StringIO()
                    with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
                        module.main([])
                    self.assertEqual(error.exception.code, 2)
                    self.assertIn("--game", stderr.getvalue())
                    self.assertIn("AZUR_PROMILIA_GAME", stderr.getvalue())

    def test_game_argument_and_configured_default(self):
        class BundleDirsCalled(Exception):
            pass

        for module in (extract, spine):
            for args, expected in (([], Path("configured-game")),
                                   (["--game", "explicit-game"], Path("explicit-game"))):
                with self.subTest(script=module.__name__, args=args):
                    with mock.patch.object(config, "GAME_ROOT", Path("configured-game")), \
                         mock.patch.object(config, "bundle_dirs", side_effect=BundleDirsCalled) as bundle_dirs:
                        with self.assertRaises(BundleDirsCalled):
                            module.main(args)
                        self.assertEqual(bundle_dirs.call_args.args[0], expected.resolve())

    def test_bundle_dirs_requires_game_root(self):
        with self.assertRaises(TypeError):
            config.bundle_dirs()

    def test_classify_character_art(self):
        self.assertEqual(extract.classify("Assets/Arts/UI/Icon/HeroHeadBig/tex_hero_head_big_112001.png"), "112001")
        self.assertEqual(extract.classify("Assets/UI/tex_icon_hero_l_101006.png"), "101006")
        self.assertIsNone(extract.classify("Assets/Arts/Live2d/104001/tex_01.png"))
        self.assertIsNone(extract.classify("Assets/UI/tex_icon_hero_l_101006.prefab"))
        self.assertEqual(extract.classify("Assets/ResourcesAssets/UI/Texture/HeroGet/tex_icon_hero_get_101003.png"), "101003")
        self.assertEqual(extract.classify("Assets/ResourcesAssets/UI/Texture/GachaHero/GachaHeroSR/tex_icon_hero_bgfull_107002__z81.png"), "107002")
        self.assertEqual(extract.classify("Assets/ResourcesAssets/UI/Texture/SoulEssenceSelect/tex_pic_soulessences_select_107002_146.png"), "107002")
        self.assertEqual(extract.classify("Assets/ResourcesAssets/UI/Texture/SoulEssenceM/tex_pic_soulessences_middle_size_101008_021.png"), "101008")
        self.assertEqual(extract.classify("Assets/ResourcesAssets/UI/Texture/SoulEssenceNotSelect/tex_pic_soulessences_notselect_108002_032.png"), "108002")
        self.assertEqual(extract.classify("Assets/ResourcesAssets/UI/Texture/SoulEssenceL/tex_icon_soulessencel_0_198.png"), "soul-198")
        self.assertEqual(extract.classify("Assets/ResourcesAssets/UI/Texture/SoulEssence/SoulEssenceGachaBg/tex_icon_soulessence_face_107001_084.png"), "107001")
        self.assertEqual(extract.classify("Assets/ResourcesAssets/UI/Texture/GachaHero/HeroSelfChoose/tex_gacha_select_chara_199003.png"), "199003")
        self.assertEqual(extract.classify("Assets/ResourcesAssets/UI/Texture/HeroGrade/tex_hero_grade_199008_bg_unlock.png"), "199008")
        self.assertIsNone(extract.classify("Assets/ResourcesAssets/UI/Texture/SoulessenceBg/tex_icon_soulessence_bg_101007_011.png"))
        self.assertIsNone(extract.classify("Assets/Arts/UI/Icon/SoulEssenceS/tex_icon_soulessences_1_218.png"))
        self.assertIsNone(extract.classify("Assets/Arts/UI/Icon/Item/tex_icon_item_hero_grade_head_107003.png"))
        self.assertIsNone(extract.classify("Assets/ResourcesAssets/UI/Texture/ShopFashionImage/Illustration/tex_mall_shop_fashion_icon_vehicle_500927.png"))
        self.assertIsNone(extract.classify("Assets/Arts/Character/Avatar/2/Mesh/Body/101006/Texture/tex_body_101006_d.tga"))

    def test_asset_categories_are_not_called_portraits(self):
        self.assertEqual(extract.image_kind("Assets/Arts/Live2d/SoulEssence/tex_01.png"), "live2d-texture")
        self.assertEqual(extract.image_kind("Assets/ResourcesAssets/UI/Texture/SoulEssenceL/tex_icon_soulessencel_0_198.png"), "魂粹图")
        self.assertEqual(extract.image_kind("Assets/ResourcesAssets/UI/Texture/SoulEssenceSelect/tex_pic_soulessences_select_107002_146.png"), "魂粹图")
        self.assertEqual(extract.image_kind("Assets/Arts/UI/Icon/HeroHeadBig/tex_hero_head_big_112001.png"), "头像/角色图标")
        self.assertEqual(extract.image_kind("Assets/Arts/Character/Avatar/Body/tex_body_101006_d.tga"), "图片")

    def test_spine_atlas_and_version(self):
        atlas = b"\xef\xbb\xbfpage-a.png\nsize:4096,4096\n\npage-b.png\nsize:4096,2048\n"
        self.assertEqual(spine.atlas_page_names(atlas), ["page-a.png", "page-b.png"])
        self.assertEqual(spine.spine_version(b"\x00\x074.2.20\x00"), "4.2.20")
        self.assertEqual(spine.atlas_export_scale(b"page.png\nscale:0.9\n"), 0.9)
        self.assertEqual(spine.atlas_export_scale(b"page.png\nsize:4096,4096\n"), 1.0)

    def test_invalid_game_does_not_create_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "output"
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                extract.main(["--game", str(Path(temp) / "missing"), "--output", str(output)])
            self.assertFalse(output.exists())

    def test_game_output_overlap_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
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
