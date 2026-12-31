"""DESIGN.md states the values the cards really use. See docs/development/skill-authoring.md."""
from pathlib import Path
import re
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
CARDS = ROOT / "src/tabetai/presentation/muse"
CSS = (CARDS / "card.css").read_text(encoding="utf-8")
PICKER = (CARDS / "templates/picker.html").read_text(encoding="utf-8")
DESIGN = (ROOT / "integrations/muse/DESIGN.md").read_text(encoding="utf-8")


def tokens(selector):
    block = CSS.split(selector + "{", 1)[1].split("}", 1)[0]
    return {name: re.findall(r"#[0-9a-f]{3,6}", value)
            for name, value in re.findall(r"(--c-[\w-]+):((?:var\([^)]*\)|[^;])+)", block)}


LIGHT, DARK = tokens("\n.card"), tokens('html[data-theme="dark"] .card')


def contrast(one, two):
    def luminance(color):
        digits = color[1:] if len(color) == 7 else "".join(c * 2 for c in color[1:])
        parts = [int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        parts = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in parts]
        return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]
    low, high = sorted((luminance(one), luminance(two)))
    return (high + .05) / (low + .05)


class DesignSpecTest(TestCase):
    def test_token_table_matches_the_css(self):
        rows = re.findall(r"^\| `(--c-[\w-]+)` \| `(#\w+)` \| `(#\w+)` \|", DESIGN, re.M)
        self.assertGreaterEqual(len(rows), 11)
        for name, light, dark in rows:
            self.assertEqual([light], LIGHT[name], name)
            self.assertEqual([dark], DARK[name], name)

    def test_picker_table_matches_the_template(self):
        table = DESIGN.split("Picker liquid-glass tokens", 1)[1].split("\n## ", 1)[0]
        for value in re.findall(r"`((?:rgba|linear-gradient|blur|#)[^`]+)`", table):
            self.assertIn(value, PICKER, value)

    def test_text_is_readable_in_both_themes(self):
        for theme in (LIGHT, {**LIGHT, **DARK}):
            for text in ("ink", "muted", "accent", "warn", "bad"):
                for ground in ("surface", "soft", "accent-bg", "warn-bg"):
                    ratio = contrast(theme[f"--c-{text}"][0], theme[f"--c-{ground}"][0])
                    self.assertGreaterEqual(ratio, 4.5, f"{text} on {ground}")

    def test_picker_text_is_readable(self):
        # The glass panel as its warm glow tints it, the least favorable ground in both themes.
        grounds = {"light": "#fef5ee", "dark": "#443b37"}
        pills = {"light": "#fde8cc", "dark": "#5f4a30"}  # the rating pill on them
        blocks = {"light": PICKER.split(".card.pk-card{", 1)[1], "dark": PICKER.split('"dark"] .card.pk-card{', 1)[1]}
        for theme, ground in grounds.items():
            color = dict(re.findall(r"--pk-(sun|sat|rating):(#\w+)", blocks[theme].split("}", 1)[0]))
            for name, on in (("sun", ground), ("sat", ground), ("rating", pills[theme])):
                self.assertGreaterEqual(contrast(color[name], on), 4.5, f"{name} in {theme}")
        for rule in (".pk-day.sel{", ".pk-slot.sel{"):
            body = PICKER.split(rule, 1)[1].split("}", 1)[0]
            text = re.search(r"[;^]color:(#\w+)", body)[1]
            for orange in re.findall(r"#ff\w{4}", body):
                self.assertGreaterEqual(contrast(text, orange), 4.5, rule)

    def test_buttons_are_tall_enough_to_tap(self):
        for source, rule in ((CSS, ".avchip{"), (PICKER, ".pk-slot{"), (PICKER, ".pk-step-btn{"), (PICKER, ".pk-nav{")):
            body = source.split("\n" + rule, 1)[1].split("}", 1)[0]
            height = re.search(r"(?:^|;)(?:min-)?height:(\d+)px", body)
            self.assertTrue(height and int(height[1]) >= 36, rule)

    def test_no_prose_under_12px(self):
        for path in [*CARDS.glob("*.py"), *CARDS.glob("templates/*.html"), CARDS / "card.css"]:
            # The 8px bullet before a tag is a dot, not text. The limit is for prose: a discount is a 10px tag.
            source = path.read_text(encoding="utf-8").replace("content:'● ';font-size:8px", "").replace(".offer{color:var(--c-accent);font-size:10px", "")
            small = [size for size in re.findall(r"font-size:([\d.]+)px", source) if float(size) < 12]
            self.assertEqual(small, [], path.name)
