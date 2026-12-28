"""Labels on a card stay readable in both themes."""
import re
import unittest
from pathlib import Path

CSS = Path(__file__).parents[1] / "src/tabetai/presentation/muse/card.css"


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


class CardContrastTest(unittest.TestCase):
    def test_the_hyakumeiten_label_meets_wcag_aa(self):
        css = CSS.read_text(encoding="utf-8")
        texts, grounds = (re.findall(rf"--c-pill-hyakumeiten-{part}:([^;]+)", css) for part in ("fg", "bg"))
        self.assertEqual(2, len(texts))  # light and dark
        for text, ground in zip(texts, grounds, strict=True):
            text = "#" + text[1:] * 2 if len(text) == 4 else text
            dark, light = sorted(map(luminance, (text, ground)))
            self.assertGreaterEqual((light + 0.05) / (dark + 0.05), 4.5)


if __name__ == "__main__":
    unittest.main()
