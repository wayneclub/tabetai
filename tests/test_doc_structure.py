"""Documents form layers. See docs/development/skill-authoring.md."""
from pathlib import Path
import re
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
MUSE = ROOT / "integrations/muse"
# A skill file may name only files in a later layer.
LAYERS = [
    ["SKILL.md"],
    ["FLOW.md"],
    ["references/abroad.md"],
    ["references/menu.md", "references/place.md", "references/recommendation.md", "references/platforms.md", "references/rednote.md", "references/booking.md", "references/opentable.md",
     "references/itinerary.md", "references/errors.md", "references/first-run.md", "references/full.md",
     "references/favorites.md"],
    ["FOOD-TOPOLOGY.md", "DESIGN.md"],
    ["FOOD-KNOWLEDGE.md"],
]
LEVEL = {name: level for level, names in enumerate(LAYERS) for name in names}


def read(name):
    return (MUSE / name).read_text(encoding="utf-8")


class SkillLayersTest(TestCase):
    def test_every_skill_file_has_a_layer(self):
        self.assertEqual({p.relative_to(MUSE).as_posix() for p in MUSE.rglob("*.md")}, set(LEVEL))

    def test_a_skill_file_names_only_lower_layers(self):
        for name, level in LEVEL.items():
            for other in LEVEL:
                if other != name and re.search(r"(?<![\w-])" + re.escape(Path(other).name), read(name)):
                    self.assertGreater(LEVEL[other], level, f"{name} names {other}")

    def test_every_skill_file_can_be_reached_from_the_entry(self):
        for name in LEVEL:
            if name != "SKILL.md":
                self.assertIn(f"`{name}`", read("SKILL.md") + read("FOOD-TOPOLOGY.md"), name)

    def test_only_the_entry_and_the_flow_use_state_numbers(self):
        for name, level in LEVEL.items():
            if level > 1:
                self.assertNotRegex(read(name), r"States? \d", name)

    def test_skill_files_do_not_need_the_repository(self):
        # Only integrations/muse is installed.
        for name in LEVEL:
            self.assertNotRegex(read(name), r"docs/|tests/|AGENTS\.md", name)

    def test_sections_named_by_the_flow_exist(self):
        headings = re.findall(r"^#{2,3} (.+)$", read("references/booking.md"), re.M)
        named = [s for line in re.findall(r"^How: (.+)$", read("FLOW.md"), re.M) for s in re.findall(r'"([^"]+)"', line)]
        self.assertGreater(len(named), 6)
        for section in named:
            self.assertIn(section, headings)


class RepositoryLinksTest(TestCase):
    def test_links_between_documents_never_form_a_circle(self):
        files = [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), *MUSE.rglob("*.md")]
        links = {}
        for path in files:
            targets = re.findall(r"\]\(([^\s)#]+\.md)[^)]*\)", path.read_text(encoding="utf-8"))
            links[path] = {(path.parent / t).resolve() for t in targets if "://" not in t} - {path}
        # The same page in another language is a switch, not a dependency.
        english, chinese = ROOT / "README.md", ROOT / "README.zh-TW.md"
        links[chinese].discard(english)

        finished = set()

        def visit(path, trail):
            if path in trail:
                self.fail("circle: " + " -> ".join(str(p.relative_to(ROOT)) for p in [*trail, path]))
            if path not in finished:
                for target in links.get(path, ()):
                    visit(target, [*trail, path])
                finished.add(path)
        for path in files:
            visit(path, [])
