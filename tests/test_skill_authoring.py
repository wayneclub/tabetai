"""Keep skill instructions in their owning file. See docs/development/skill-authoring.md."""
from pathlib import Path
import re
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
MUSE = ROOT / "integrations/muse"
SECTIONS = ["Scope", "Speed rules", "Recommend", "When to read more", "Always", "Service area"]
MAX_BYTES = {"SKILL.md": 10_000, "FLOW.md": 12_000, "DESIGN.md": 14_000,
             "references/menu.md": 4_000, "references/booking.md": 22_000, "references/recommendation.md": 13_000,
             "references/place.md": 4_000, "references/platforms.md": 4_000, "references/errors.md": 3_000,
             "references/opentable.md": 3_000, "references/itinerary.md": 6_000,
             "references/first-run.md": 4_000, "references/full.md": 2_000, "references/favorites.md": 3_000,
             "references/rednote.md": 2_000, "references/food-guide.md": 4_000}
FILES = {name: MUSE / name for name in MAX_BYTES}
HISTORY = r"\b20\d\d-\d\d-\d\d\b|Wayne|verified live|real-device|researched"


def body(name):
    text = FILES[name].read_text(encoding="utf-8")
    return text.split("\n---\n", 1)[1] if text.startswith("---\n") else text


def rules(text):
    """Paragraphs, bullets, steps and table rows, each joined to one line."""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return [" ".join(block.split())
            for block in re.split(r"\n\s*\n|\n(?=\s*(?:[-*|]|\d+\.) ?)", text) if block.strip()]


class SkillAuthoringTest(TestCase):
    def test_skill_sections_keep_their_order(self):
        found = [h.split(" (")[0] for h in re.findall(r"^## (.+)$", body("SKILL.md"), re.M)]
        self.assertEqual(found, SECTIONS)

    def test_files_stay_small_enough_to_read_in_a_run(self):
        for name, limit in MAX_BYTES.items():
            self.assertLess(FILES[name].stat().st_size, limit, name)

    def test_one_rule_per_bullet(self):
        for name in FILES:
            for rule in rules(body(name)):
                self.assertLessEqual(len(rule), 600, f"{name}: split this: {rule[:80]}")

    def test_no_rule_is_written_twice(self):
        seen = {}
        for name in FILES:
            for rule in rules(body(name)):
                if len(rule) < 80:
                    continue
                self.assertNotIn(rule, seen, f"{name} repeats {seen.get(rule)}: {rule[:80]}")
                seen[rule] = name

    def test_files_named_in_skill_files_exist(self):
        for name in FILES:
            for target in re.findall(r"`((?:references/)?[A-Z\w-]+\.md)`", body(name)):
                self.assertTrue((MUSE / target).is_file(), f"{name}: {target}")

    def test_sections_named_in_the_references_exist(self):
        for name in ("references/booking.md", "references/recommendation.md", "references/place.md", "references/platforms.md",
                     "references/itinerary.md"):
            text = body(name)
            headings = re.findall(r"^#{2,3} (.+)$", text, re.M)
            table = text.split("\n## ", 1)[0]
            for row in re.findall(r"^\| [^|]+ \| ([^|]+) \|$", table, re.M)[1:]:
                for section in re.split(r", (?=[A-Z])", row.strip()):
                    self.assertTrue(any(h.startswith(section) for h in headings), f"{name}: {section}")

    def test_a_pick_with_missing_details_leads_to_the_flow(self):
        row = next(line for line in body("SKILL.md").splitlines() if line.startswith("| User picks"))
        self.assertIn("may still be missing", row)
        self.assertIn("`FLOW.md` State 6 on", row)

    def test_no_history_in_skill_files(self):
        for name in FILES:
            # Command examples may show a date.
            text = re.sub(r"```.*?```", "", body(name), flags=re.S)
            self.assertNotRegex(text, HISTORY, name)

    def test_the_web_is_a_judgement_with_a_few_hard_limits(self):
        self.assertIn("The aim is a place the user wants to go to", body("SKILL.md"))
        section = body("references/errors.md").split("## The program or the web")[1]
        self.assertNotIn("|---", section)  # a table of cases misses whatever nobody thought of
        text = " ".join(section.split())
        for limit in ("not checked by us", "as text, not cards", "never say that seats are free",
                      "Never open a site that refused", "search --name"):
            self.assertIn(limit, text)
