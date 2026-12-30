"""Labels on a card stay readable in both themes."""
import re
import unittest
from pathlib import Path

CSS = Path(__file__).parents[1] / "src/tabetai/presentation/muse/card.css"


def luminance(color):
    if len(color) == 4:
        color = "#" + "".join(c * 2 for c in color[1:])
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    red, green, blue = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


class CardContrastTest(unittest.TestCase):
    def test_every_label_meets_wcag_aa(self):
        css = CSS.read_text(encoding="utf-8")
        for label in sorted(set(re.findall(r"--c-pill-([a-z-]+)-fg:", css))):
            # One color pair for light, one for a dark system and one for a dark page.
            texts, grounds = (re.findall(rf"--c-pill-{label}-{part}:([^;]+)", css) for part in ("fg", "bg"))
            self.assertEqual(3, len(texts), label)
            for text, ground in zip(texts, grounds, strict=True):
                for color in re.findall(r"#[0-9a-f]+", ground):  # both ends of a gradient
                    with self.subTest(label=label, text=text, ground=color):
                        dark, light = sorted(map(luminance, (text, color)))
                        self.assertGreaterEqual((light + 0.05) / (dark + 0.05), 4.5)

    def test_a_dark_page_looks_like_a_dark_system(self):
        css = CSS.read_text(encoding="utf-8")
        system = css.split("@media (prefers-color-scheme:dark){\n")[1].split("\n}\n")[0]
        for rule in system.splitlines():
            self.assertIn('html[data-theme="dark"] ' + rule, css)


if __name__ == "__main__":
    unittest.main()
