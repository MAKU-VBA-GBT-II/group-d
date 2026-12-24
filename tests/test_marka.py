"""Rapor kimliği dosyaları (#113)."""
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from matplotlib.ft2font import FT2Font

MARKA = Path(__file__).resolve().parents[1] / "assets/marka"


class MarkaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = (MARKA / "marka.css").read_text(encoding="utf-8")

    def test_fonts_exist_with_turkish_letters_and_license(self):
        fonts = re.findall(r'url\("([^"]+)"\)', self.css)
        self.assertEqual(len(fonts), 3)
        self.assertEqual({p.name for p in (MARKA / "fonts").glob("*.ttf")}, {Path(f).name for f in fonts})
        for font in fonts:
            with self.subTest(font):
                cmap = FT2Font(str(MARKA / font)).get_charmap()
                self.assertFalse([c for c in "ğĞşŞıİçÇöÖüÜ%,·−" if ord(c) not in cmap])
        for name in ("SourceSans3", "SourceSerif4"):
            text = (MARKA / f"fonts/LICENSE-{name}.md").read_text(encoding="utf-8")
            self.assertIn("SIL Open Font License, Version 1.1", text)

    def test_nothing_is_loaded_from_the_internet(self):
        self.assertNotIn("http", self.css)
        for logo in MARKA.glob("logo-*.svg"):
            root = ET.parse(logo).getroot()
            self.assertTrue(root.get("viewBox"), logo.name)
            tags = {e.tag.rsplit("}", 1)[-1] for e in root.iter()}
            self.assertLessEqual(tags, {"svg", "title", "path"}, logo.name)

    def test_minimum_text_sizes(self):
        sizes = {k: float(v) for k, v in re.findall(r"--boy-([a-z-]+): ([\d.]+)pt", self.css)}
        self.assertGreaterEqual(sizes.pop("tablo"), 8.5)
        self.assertGreaterEqual(min(sizes.values()), 9.5)


if __name__ == "__main__":
    unittest.main()
