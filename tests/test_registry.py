"""One table decides which provider answers a command, and whose limits apply."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai.providers import registry
from tabetai.providers.cooldown import Cooldown, failure
from tabetai.providers.tablecheck import TableCheckAPIError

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

    def test_every_provider_answers_every_shared_command(self):
        self.assertEqual(set(registry.names()), set(URLS))
        for name in registry.names():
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
        payload = self.limited("ikyu", HTTPError("u", 403, "denied", None, None))
        self.assertEqual(payload["retry"], "user")
        self.assertIn("Ikyu refused access", payload["next_step"])
        self.assertEqual(Cooldown("ikyu").remaining(), 0)

    def test_an_ordinary_error_is_left_alone(self):
        self.assertEqual(self.limited("ikyu", ValueError("bad date")), {"error": "bad date"})
