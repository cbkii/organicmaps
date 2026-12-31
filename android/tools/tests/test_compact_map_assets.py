"""InCar reuses the closest retained atlas above xhdpi in both themes."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

SYMBOLS = Path(__file__).resolve().parents[3] / "data/symbols"


def symbol_names(density, theme):
    root = ET.parse(SYMBOLS / density / theme / "symbols.xml")
    return {item.attrib["name"] for item in root.iter("symbol")}


class CompactMapAssetsTest(unittest.TestCase):
    def test_no_symbol_lost_when_resolving_nearest_density(self):
        # A scale formerly mapped to 6plus can round to either adjacent tier.
        for theme in ("dark", "light"):
            for source, target in (("6plus", "xhdpi"), ("6plus", "xxhdpi"), ("xxxhdpi", "xxhdpi")):
                with self.subTest(theme=theme, source=source, target=target):
                    required = symbol_names(source, theme)
                    self.assertTrue(required)
                    self.assertFalse(required - symbol_names(target, theme))
