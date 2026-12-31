"""Keep platform identifiers in profiles, not in shared decisions."""
import ast
from collections import Counter
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tabetai.domain.platforms import DEFAULT, MAP_SOURCE, PLATFORMS, facts
from tabetai.providers import registry
from tabetai.providers.profiles import PROFILES

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "tabetai"
NAMES = {p.name for p in PROFILES}

# Fixed wire keys, protocol-specific handlers and non-provider homonyms.
# Counts are exact so a second branch in the same module cannot hide here.
EXCEPTIONS = Counter({
    ("domain/context_fit.py", "omakase"): 1,
    ("domain/cuisines.py", "omakase"): 2,
    ("domain/google_reviews.py", "google_maps"): 2,
    ("application/integration/opentable.py", "opentable"): 2,
    ("application/workspace/favorites.py", "google_maps"): 2,
    ("application/host/media.py", "inline"): 1,
    ("application/host/updates.py", "inline"): 1,
})


def platform_literals(source, names):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.casefold() in names:
            yield node.lineno, node.value.casefold()


class PlatformFactsTest(TestCase):
    def test_no_new_platform_literals_in_shared_modules(self):
        found = Counter()
        for layer in ("application", "commands", "domain", "presentation"):
            for path in sorted((PACKAGE / layer).rglob("*.py")):
                relative = path.relative_to(PACKAGE).as_posix()
                for line, name in platform_literals(path.read_text(encoding="utf-8"), NAMES):
                    found[relative, name] += 1
                    if found[relative, name] > EXCEPTIONS[relative, name]:
                        self.fail(f"{relative}:{line} move {name!r} to platform facts")
        self.assertEqual(found, EXCEPTIONS)

    def test_guard_detects_future_names_and_ignores_comments(self):
        code = "# future\nif name in ('FUTURE', 'other'): pass"
        self.assertEqual(list(platform_literals(code, {"future"})), [(2, "future")])

    def test_rules_resolve_to_real_profiles(self):
        self.assertEqual(DEFAULT, registry.DEFAULT)
        self.assertFalse(PLATFORMS.keys() - NAMES)
        self.assertTrue(facts(MAP_SOURCE).rating)
        for profile in PROFILES:
            rule = profile.facts
            self.assertIs(rule, facts(profile.name))
            self.assertIn(rule.menu_page, ("", "independent", "after_courses"))
            if rule.per_person:
                self.assertTrue(rule.points)
                self.assertEqual(len(rule.per_person), 4)
            if rule.icon:
                self.assertTrue(rule.badge)
                self.assertIn(rule.icon, {f"https://{host}/favicon.ico" for host in profile.hosts})
        for ranks in ([p.facts.contact for p in PROFILES], [p.facts.budget for p in PROFILES]):
            self.assertEqual(sorted(filter(None, ranks)), list(range(1, sum(bool(n) for n in ranks) + 1)))

    def test_an_installed_package_carries_every_logo(self):
        from tabetai.presentation.muse.assets import platform_icon_data_uri
        logos = {p.stem for p in (PACKAGE / "presentation/muse/platforms").glob("*.webp")}
        # The booking systems of own sites are no platforms of ours, so only their picture is kept.
        from tabetai.presentation.muse.sellers import _DIRECT_LABELS
        from tabetai.providers.adapters.official_site import SYSTEMS
        self.assertEqual(logos, {name for name, rule in PLATFORMS.items() if rule.logo_bg} | set(_DIRECT_LABELS))
        self.assertEqual((NAMES | set(SYSTEMS)) - logos, set(), "a card would show a letter instead of the logo")
        for name in logos:
            self.assertTrue(platform_icon_data_uri(name).startswith("data:image/webp;base64,"))

    def test_directory_readers_do_not_change_live_slots_or_bypass_pauses(self):
        live = {"kakao": object()}
        partner = {"catchtable": object()}
        with patch.object(registry, "Cooldown") as pause, patch.object(registry, "resolve") as resolve:
            pause.return_value.remaining.return_value = 0
            pause.return_value.refused.return_value = False
            for market, primary in (("US", "kakao"), ("KR", "tablecheck")):
                self.assertEqual(registry.directory_catalogs(market, primary, live, partner), live)
            self.assertFalse(registry.directory_catalogs("KR", "naver", {}, partner))
            resolve.assert_not_called()
            routed = registry.directory_catalogs("KR", "naver", live, partner)
            self.assertEqual(set(routed), {"tablecheck", "catchtable", "kakao"})
            self.assertIs(routed["catchtable"], partner["catchtable"])
            pause.return_value.refused.return_value = True
            self.assertEqual(registry.directory_catalogs("KR", "naver", live, partner), {**live, **partner})
            self.assertEqual(set(live), {"kakao"})
            resolve.assert_called_once_with("tablecheck")
