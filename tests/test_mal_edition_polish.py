# SPDX-License-Identifier: GPL-3.0-or-later
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from library.edition_branding import SOURCE_DIR, EDITION_DIR, recolor_icon, load_edition_icon
from tools.check_public_config import validate_defaults
from tools.prepare_mal_icons import ICO_SIZES, prepare_icons


class EditionPolishTests(unittest.TestCase):
    def test_recolour_preserves_alpha_and_neutral_details(self):
        image = Image.new("RGBA", (4, 1))
        image.putdata([(0, 180, 160, 255), (40, 100, 90, 120), (255, 255, 255, 255), (0, 0, 0, 0)])
        pixels = list(recolor_icon(image).getdata())
        self.assertGreater(pixels[0][2], pixels[0][0])
        self.assertGreater(pixels[0][0], pixels[0][1])
        self.assertEqual([p[3] for p in pixels], [255, 120, 255, 0])
        self.assertEqual(pixels[2:], [(255, 255, 255, 255), (0, 0, 0, 0)])

    def test_original_asset_generation_and_attribution(self):
        root = Path(__file__).resolve().parents[1]
        generated = root / EDITION_DIR
        # The CI prepares the actual credited assets before running this test.
        with tempfile.TemporaryDirectory() as tmp:
            import shutil
            target = Path(tmp)
            shutil.copytree(root / SOURCE_DIR, target / SOURCE_DIR)
            prepare_icons(target)
            with Image.open(target / EDITION_DIR / "icon.ico") as icon:
                self.assertTrue(set(ICO_SIZES).issubset(icon.ico.sizes()))
            self.assertIn("Mugen Art Lab", (target / EDITION_DIR / "AUTHOR.md").read_text(encoding="utf-8"))
            self.assertTrue((target / EDITION_DIR / "LICENSE").is_file())
            with Image.open(target / SOURCE_DIR / "64.png") as original:
                actual = load_edition_icon(target)
                self.assertEqual(actual.size, original.size)
                self.assertNotEqual(actual.tobytes(), original.convert("RGBA").tobytes())

    def test_approved_config_defaults_and_personal_values(self):
        before = 'config:\n  COM_PORT: AUTO\n  WEATHER_API_KEY: ""\ndisplay:\n  REVISION: A\n'
        self.assertTrue(validate_defaults(before, before + '  USB_LOCATION_PATH: ""\n  KEEP_RUNNING_ON_DISCONNECT: false\n'))
        self.assertFalse(validate_defaults(before, before.replace("AUTO", "COM16")))
        self.assertFalse(validate_defaults(before, before + '  USB_LOCATION_PATH: private-path\n'))
        self.assertFalse(validate_defaults(before, before + '  KEEP_RUNNING_ON_DISCONNECT: true\n'))
        self.assertFalse(validate_defaults(before, before + '  KEEP_RUNNING_ON_DISCONNECT: 0\n'))
        self.assertFalse(validate_defaults(before, before.replace('WEATHER_API_KEY: ""', 'WEATHER_API_KEY: test-key')))
        with self.assertRaises(ValueError):
            validate_defaults(before, before + '  REVISION: A\n')


if __name__ == "__main__":
    unittest.main()
