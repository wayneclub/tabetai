"""One table decides which provider answers a command, and whose limits apply."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.providers.transport.errors import status_error
from tabetai.providers import registry
from tabetai.providers.transport.cooldown import Cooldown, failure
from tabetai.providers.adapters.tablecheck import TableCheckAPIError

URLS = {"tabelog": "https://tabelog.com/tw/tokyo/A1301/A130101/13000001/",
        "tablecheck": "https://www.tablecheck.com/en/shops/demo/reserve",
        "ikyu": "https://restaurant.ikyu.com/100001/",
        "hotpepper": "https://www.hotpepper.jp/strJ000000001/"}


class RegistryTest(TestCase):
    def test_an_official_url_finds_its_provider(self):
        for name, url in URLS.items():
            self.assertEqual(registry.resolve(url=url).name, name)

    def test_a_named_provider_wins_and_tabelog_is_the_default(self):
        self.assertEqual(registry.resolve("ikyu", URLS["tabelog"]).name, "ikyu")
        for url in (None, "", "https://evil.example/100001/", "http://restaurant.ikyu.com/100001/"):
            self.assertEqual(registry.resolve(url=url).name, "tabelog")

    def test_existing_full_catalogs_keep_their_lookup_contract(self):
        for name in URLS:
            provider = registry.resolve(name)
            for command in ("search", "detail", "card", "gallery", "booking_check"):
                self.assertTrue(callable(getattr(provider, command)), f"{name}.{command}")
            catalog = provider.catalog()
            for lookup in ("search", "detail", "enrich", "gallery", "restaurant_id", "booking_link",
                           "availability_slots"):
                self.assertTrue(callable(getattr(catalog, lookup)), f"{name}.{lookup}")

    def test_the_cli_names_no_provider_in_a_branch(self):
        source = (ROOT / "src/tabetai/cli.py").read_text(encoding="utf-8")
        self.assertNotRegex(source, r'provider == "|(?:ikyu|hotpepper|tablecheck)\.\w+\(')


class ProviderLimitsTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict("os.environ", {"TABETAI_CACHE_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def limited(self, name, error):
        with self.assertRaises(type(error)) as caught, registry.resolve(name).limits():
            raise error
        return failure(caught.exception)

    def test_a_limit_pauses_only_the_provider_that_sent_it(self):
        payload = self.limited("tablecheck", TableCheckAPIError("busy", status=429, retry_after="90"))
        self.assertEqual((payload["provider"], payload["retry"], payload["retry_after_s"]), ("tablecheck", "once", 90))
        self.assertIn("TableCheck is busy", payload["next_step"])
        self.assertIn("`wait --provider tablecheck`", payload["next_step"])
        self.assertEqual(Cooldown().remaining(), 0)
        with self.assertRaises(HTTPError) as paused, registry.resolve("tablecheck").limits():
            self.fail("a paused provider must not be called")
        self.assertEqual(failure(paused.exception)["provider"], "tablecheck")
        with registry.resolve("hotpepper").limits():
            pass

    def test_a_refusal_names_the_provider_and_starts_no_timer(self):
        payload = self.limited("ikyu", status_error("u", 403, "denied", None))
        self.assertEqual(payload["retry"], "user")
        self.assertIn("Ikyu refused access", payload["next_step"])
        self.assertEqual(Cooldown("ikyu").remaining(), 0)

    def test_an_ordinary_error_is_left_alone(self):
        self.assertEqual(self.limited("ikyu", ValueError("bad date")), {"error": "bad date"})

    def test_another_providers_limit_does_not_pause_this_one(self):
        error = status_error("u", 429, "busy", None)
        error.payload = {"provider": "kakao"}
        with self.assertRaises(type(error)), registry.resolve("naver").limits():
            raise error
        self.assertEqual(Cooldown("naver").remaining(), 0)
        self.assertEqual(error.payload["provider"], "kakao")


class ExtensionTest(TestCase):
    def test_search_only_provider_needs_no_command_wrappers(self):
        from types import SimpleNamespace
        from tabetai.providers.profiles import Profile

        class Directory:
            def search(self, query):
                return [{"name": query.keyword}]

        source = registry.Provider(Profile("demo", "Demo", frozenset({"demo.example"})))
        with patch.dict(registry._PROVIDERS, {"demo": source}, clear=True), \
             patch.object(registry, "import_module", return_value=SimpleNamespace(create_catalog=Directory)) as load:
            self.assertEqual(registry.names("search"), ["demo"])
            for command in ("detail", "recommend", "vacancy", "booking-check", "session-sync"):
                self.assertEqual(registry.names(command), [])
            self.assertEqual(registry.booking_sources(), {})
            self.assertEqual(registry.beside("main"), ({}, {"demo": "not_connected"}))
            load.assert_not_called()
            result = source.search(SimpleNamespace(keyword="sushi"))
            self.assertEqual(result, {"provider": "demo", "status": "ok",
                                      "results": [{"name": "sushi"}], "count": 1})
            load.assert_called_once_with("tabetai.providers.adapters.demo")

    def test_profiles_preserve_card_labels_and_session_scope(self):
        labels = registry.card_labels()
        self.assertNotIn(registry.DEFAULT, labels)
        for name, label in (("ikyu", "一休.com"), ("hotpepper", "Hot Pepper"), ("tablecheck", "TableCheck")):
            self.assertEqual(labels[name], label)
        for name in registry.names("session-sync"):
            profile = registry.resolve(name).profile
            self.assertIn(profile.session["domain"], profile.hosts)

    def test_broken_optional_catalog_does_not_abort_discovery(self):
        with patch.dict(registry._PROVIDERS, {n: registry.resolve(n) for n in URLS}, clear=True), \
             patch.object(registry.Cooldown, "remaining", return_value=0), \
             patch.object(registry.Cooldown, "refused", return_value=False), \
             patch.object(registry.Provider, "catalog", side_effect=[ValueError("config"), "b", "c"]):
            catalogs, states = registry.beside("tabelog")
        self.assertEqual(states, {"tablecheck": "failed"})
        self.assertEqual(catalogs, {"ikyu": "b", "hotpepper": "c"})


    def test_booking_link_only_needs_no_directory(self):
        from tabetai.providers.profiles import Profile

        source = registry.Provider(Profile("link", "Link", frozenset({"link.example"}),
                                           commands=frozenset(), booking_module="link"))
        with patch.dict(registry._PROVIDERS, {"link": source}, clear=True), patch.object(registry, "import_module") as load:
            self.assertEqual(registry.names("booking-check"), ["link"])
            self.assertEqual(registry.names("search"), [])
            self.assertEqual(registry.booking_sources(), {})
            load.assert_not_called()
