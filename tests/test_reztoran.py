"""Offline unit tests for the pure-HTTP Reztoran client and adapter."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import markets, registry
from tabetai.providers.adapters import reztoran as adapter
from tabetai.providers.clients import reztoran as client

FIXTURES = Path(__file__).parent / "fixtures" / "reztoran"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class ReztoranParsingTest(TestCase):
    def test_slug_of_accepts_bare_path_and_url_and_rejects_userinfo(self):
        self.assertEqual(client.slug_of("ali-ocakbasi-karakoy"), "ali-ocakbasi-karakoy")
        self.assertEqual(client.slug_of("/restoranlar/ali-ocakbasi-karakoy"), "ali-ocakbasi-karakoy")
        self.assertEqual(
            client.slug_of("https://www.reztoran.com/restoranlar/ali-ocakbasi-karakoy"),
            "ali-ocakbasi-karakoy",
        )
        self.assertIsNone(client.slug_of("https://user:pass@www.reztoran.com/restoranlar/ali-ocakbasi-karakoy"))
        self.assertIsNone(client.slug_of("https://evil.example/restoranlar/ali-ocakbasi-karakoy"))

    def test_widget_url_validation_rejects_userinfo_and_wrong_kind(self):
        ok = "https://widget.reztoran.com/rezervasyonal/TESTTOKEN1?source=website"
        self.assertTrue(client.is_widget_url(ok, kind="rezervasyonal"))
        self.assertFalse(client.is_widget_url(ok, kind="siparisal"))
        self.assertFalse(client.is_widget_url("https://u:p@widget.reztoran.com/rezervasyonal/TEST"))
        self.assertFalse(client.is_widget_url("https://evil.example/rezervasyonal/TEST"))
        self.assertIn("lang=de", adapter.booking_link(ok, "de"))
        self.assertEqual(client.resolve_district("Karaköy"), "beyoglu")
        self.assertEqual(client.resolve_district("Bebek"), "besiktas")
        self.assertEqual(client.resolve_district("Nişantaşı"), "sisli")
        self.assertEqual(client.resolve_cuisine("Italian"), "italyan")
        self.assertEqual(client.resolve_cuisine("pasta"), "makarna")
        self.assertEqual(client.resolve_cuisine("Japanese"), "uzak-dogu-mutfagi")
        self.assertIsNone(client.resolve_cuisine("cocktail"))

    def test_widget_locale_mapping(self):
        self.assertEqual(client.widget_locale("tr"), "tr")
        self.assertEqual(client.widget_locale("en-US"), "en")
        self.assertEqual(client.widget_locale("de_DE"), "de")
        self.assertEqual(client.widget_locale("nl"), "nl")
        self.assertEqual(client.widget_locale("es-ES"), "es")
        self.assertEqual(client.widget_locale("zh-TW"), "en")
        self.assertEqual(client.widget_locale("ja"), "en")

    def test_parse_directory_cards(self):
        rows = client.parse_directory(_fixture("directory.html"))
        self.assertEqual(len(rows), 2)
        first = rows[0]
        self.assertEqual(first["id"], "ali-ocakbasi-karakoy")
        self.assertEqual(first["name"], "Ali Ocakbaşı Karaköy")
        self.assertEqual(first["area"], "Beyoğlu")
        self.assertEqual(first["cuisine"], "Et, Kebap")
        self.assertEqual(first["price_level"], 4)
        self.assertEqual(first["rating"], 4.6)
        self.assertEqual(first["reviews"], 4824)
        self.assertEqual(first["rating_origin"], "google_maps")
        self.assertTrue(first["has_reztoran_card"])
        self.assertEqual(first["photo_url"], "https://www.reztoran.com/media/q2egne3m/ali-ocakbasi-karakoy-kapak.webp")
        self.assertEqual(first["services"], ["reservation"])

        second = rows[1]
        self.assertEqual(second["services"], ["reservation", "order"])
        self.assertIsNotNone(second["menu_url"])

    def test_filter_and_sort_rows(self):
        rows = client.parse_directory(_fixture("directory.html"))
        by_rating = client.filter_and_sort_rows(rows, sort="rating")
        self.assertEqual([r["id"] for r in by_rating], ["2tek-alaf-kurucesme", "ali-ocakbasi-karakoy"])
        by_reviews = client.filter_and_sort_rows(rows, sort="reviews")
        self.assertEqual([r["id"] for r in by_reviews], ["ali-ocakbasi-karakoy", "2tek-alaf-kurucesme"])
        by_price_asc = client.filter_and_sort_rows(rows, sort="price_asc")
        self.assertEqual([r["id"] for r in by_price_asc], ["2tek-alaf-kurucesme", "ali-ocakbasi-karakoy"])
        filtered = client.filter_and_sort_rows(rows, min_rating=4.7, max_price=3)
        self.assertEqual([r["id"] for r in filtered], ["2tek-alaf-kurucesme"])

    def test_parse_detail_extracts_gallery_awards_geo_faqs_and_links(self):
        info = client.parse_detail(_fixture("detail.html"), "ali-ocakbasi-karakoy")
        self.assertEqual(info["name"], "Ali Ocakbaşı Karaköy")
        self.assertEqual(info["rating"], 4.6)
        self.assertEqual(info["reviews"], 4824)
        self.assertEqual(info["price_level"], 4)
        self.assertEqual(info["awards"], ["Gault&Millau 2024", "Michelin Bib Gourmand"])
        self.assertEqual(len(info["hero_photo_urls"]), 2)
        self.assertEqual(info["geo"], {"lat": 41.0224857, "lng": 28.9727743})
        self.assertEqual(info["faqs"][0]["question"], "What is the signature dish?")
        self.assertIn("rezervasyonal", info["booking_url"])
        self.assertIn("siparisal", info["menu_url"])
        self.assertFalse(info["is_open_now"])
        self.assertNotIn("hours", info)  # the page has the hours of today only
        self.assertRegex(info["some_hours"], r"^[A-Z][a-z]+day: \d{2}:\d{2}[–-]\d{2}:\d{2}$")

    def test_parse_detail_ignores_badge_spans_when_cuisine_missing(self):
        sample = """
        <h1 class="detay-ad">Usla - Kanyon</h1>
        <div class="detay-rozetler">
            <span class="rozet-rkart">Reztoran Card</span>
            <span class="rozet-kapali"><span class="metin-uzun">Şu an kapalı</span><span class="metin-kisa">Kapalı</span></span>
            <span class="rozet-paket rozet-etkinlik">Etkinlik</span>
            <span>&#x15E;i&#x15F;li</span>·<span>&#x20BA;&#x20BA;</span>
        </div>
        """
        info = client.parse_detail(sample, "usla-kanyon")
        self.assertEqual(info["district"], "Şişli")
        self.assertIsNone(info["cuisine"])
        self.assertEqual(info["price_level"], 2)

    def test_parse_widget_page_and_menu_page(self):
        meta = client.parse_widget_page(_fixture("widget.html"))
        self.assertEqual(meta["api_availability"], "https://widget.reztoran.com/v2/api/TESTENC/availability")
        self.assertEqual(meta["merchant_id"], 286)
        self.assertEqual(meta["min_kisi"], 2)
        self.assertEqual(meta["max_kisi"], 10)
        self.assertEqual(meta["max_gun"], 90)
        self.assertEqual(meta["languages"], ["tr", "en", "de", "nl", "es"])
        self.assertIn("Grifin Han", meta["address"])

        items = client.parse_menu_page(_fixture("menu.html"))
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["category"], "TAŞ FIRINDAN")
        self.assertEqual(items[0]["name"], "Fındık Lahmacun")
        self.assertEqual(items[0]["price"], 160.0)
        self.assertEqual(items[0]["currency"], "TRY")
        self.assertTrue(items[0]["photo_url"].startswith("https://imagedelivery.net/"))
        self.assertEqual(items[1]["category"], "TATLILAR")
        self.assertEqual(items[1]["name"], "Künefe")
        self.assertEqual(items[1]["price"], 1250.0)

    def test_menu_price_preserves_locale_and_rejects_ambiguous_range(self):
        self.assertEqual(client._parse_menu_price("1.250,00 TL"),(1250.0,"TRY"))
        self.assertEqual(client._parse_menu_price("USD 1,250.00"),(1250.0,"USD"))
        self.assertEqual(client._parse_menu_price("$25"),(25.0,None))
        self.assertEqual(client._parse_menu_price("160-200 TL"),(None,None))
        rows=client.parse_menu_page(_fixture("menu.html"))
        self.assertEqual(rows[0]["section"],"TAŞ FIRINDAN")
        self.assertEqual(rows[0]["source"],"order_menu")

    def test_normalize_availability_and_meal_filter(self):
        payload = json.loads(_fixture("availability.json"))
        all_slots = client.normalize_availability(payload, date="2027-01-05", people=2)
        self.assertTrue(all_slots["available"])
        self.assertEqual(all_slots["slots"], ["12:00", "19:00", "20:30"])
        self.assertTrue(all_slots["waitlist_active"])
        self.assertEqual(all_slots["party_limits"], {"min": 2, "max": 10, "max_days_ahead": 90})

        dinner = client.normalize_availability(payload, date="2027-01-05", people=2, meal="dinner")
        self.assertEqual(dinner["slots"], ["19:00", "20:30"])
        lunch = client.normalize_availability(payload, date="2027-01-05", people=2, meal="lunch")
        self.assertEqual(lunch["slots"], ["12:00"])


class ReztoranAdapterAndRegistryTest(TestCase):
    def _fake_client(self):
        calls: list[str] = []

        class FakeClient:
            def fetch_directory(self, **kwargs):
                calls.append(f"dir:{kwargs}")
                return _fixture("directory.html")

            def fetch_detail(self, slug):
                calls.append(f"detail:{slug}")
                return _fixture("detail.html")

            def fetch_widget_page(self, widget_url, *, locale="tr"):
                calls.append(f"widget:{locale}")
                return _fixture("widget.html")

            def fetch_menu_page(self, menu_url, *, locale="tr"):
                calls.append(f"menu:{locale}")
                return _fixture("menu.html")

            def fetch_availability(self, api_url, *, date, people):
                calls.append(f"avail:{date}:{people}")
                return json.loads(_fixture("availability.json"))

        return FakeClient(), calls

    def test_registry_resolves_name_and_url_and_tr_route(self):
        self.assertEqual(registry.resolve("reztoran", None).name, "reztoran")
        self.assertEqual(
            registry.resolve(None, "https://www.reztoran.com/restoranlar/ali-ocakbasi-karakoy").name,
            "reztoran",
        )
        self.assertIn("reztoran", markets.route("TR", "discover").direct)
        self.assertIn("reztoran", markets.route("TR", "seats").direct)

    def test_gallery_reuses_detail_photos_without_extra_request(self):
        fake, calls = self._fake_client()
        cat = adapter.create_catalog(fake)
        info = cat.detail("ali-ocakbasi-karakoy", "en")
        photos = cat.gallery(info, "en")
        self.assertEqual(len(photos), 2)
        self.assertEqual(calls, ["detail:ali-ocakbasi-karakoy"])

    def test_search_enrich_menu_and_booking_check(self):
        fake, calls = self._fake_client()
        cat = adapter.create_catalog(fake)

        rows = cat.search(SearchQuery(area="Istanbul", market="TR", genre="kebab", sort="rating", limit=5))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["id"], "2tek-alaf-kurucesme")

        enriched = cat.enrich(rows[1], locale="zh-TW", menu_mode="always")
        self.assertEqual(enriched["menu_status"], "loaded")
        self.assertEqual(len(enriched["menu"]), 2)
        self.assertIn("menu:zh-TW", calls)

        args = argparse.Namespace(
            url="https://www.reztoran.com/restoranlar/ali-ocakbasi-karakoy",
            restaurant_id=None,
            date="2027-01-05",
            people=2,
            meal="dinner",
            locale="de",
        )
        res = adapter.booking_check(args, catalog=cat)
        self.assertEqual(res["source"], "reztoran")
        self.assertTrue(res["available"])
        self.assertEqual(res["slots"], ["19:00", "20:30"])
        self.assertEqual(res["locale"], "de")
        self.assertIn("lang=de", res["booking_url"])

    def test_a_day_without_times_says_why(self):
        fake, _ = self._fake_client()
        empty = {"status": "ok", "areas": [], "ayarlarMeta": {"min_kisi": 2, "max_kisi": 10, "max_gun": 90}}
        full = {"status": "ok", "areas": [{"name": "SALON", "slots": [{"time": "19:00", "status": "full"}]}]}

        def check(answer, date="2027-01-05", people=2):
            fake.fetch_availability = lambda *_, **__: answer
            found = adapter.booking_check(argparse.Namespace(
                url="https://www.reztoran.com/restoranlar/ali-ocakbasi-karakoy", restaurant_id=None, date=date, time="19:00",
                people=people, meal=None, locale="en"), catalog=adapter.create_catalog(fake))
            return found["slot_available"], found["availability_status"], found.get("availability_reason")

        self.assertEqual(check(full), (False, "unavailable", None))
        self.assertEqual(check(empty), (None, "unknown", "slots_not_listed"))
        self.assertEqual(check(empty, people=12), (False, "unavailable", "party_too_large"))
        self.assertEqual(check(empty, people=1), (False, "unavailable", "party_too_small"))
        self.assertEqual(check(empty, date="2099-01-05"), (None, "not_open_yet", "after_the_last_day_on_sale"))

    def test_menu_retries_with_branch_params_on_branch_selector_page(self):
        seen_urls: list[str] = []

        class BranchClient:
            def fetch_detail(self, slug):
                return _fixture("detail.html")

            def fetch_menu_page(self, menu_url, *, locale="tr"):
                seen_urls.append(menu_url)
                if "branch=1" not in menu_url:
                    return "<title>ALİ OCAKBAŞI - Şube Seçin</title>"
                return _fixture("menu.html")

        cat = adapter.create_catalog(BranchClient())
        out = cat.menu("ali-ocakbasi-karakoy", "en")
        self.assertEqual(out["menu_status"], "loaded")
        self.assertEqual(len(out["menu"]), 2)
        self.assertEqual(len(seen_urls), 2)
        self.assertIn("restoran=ali-ocakbasi-karakoy", seen_urls[1])
        self.assertIn("branch=1", seen_urls[1])

    def test_vacancy_uses_direct_availability_slots_without_directory_search(self):
        from tabetai.application.search.availability import vacancy

        fake, calls = self._fake_client()
        cat = adapter.create_catalog(fake)
        args = argparse.Namespace(
            name=None,
            id=None,
            url="https://www.reztoran.com/restoranlar/ali-ocakbasi-karakoy",
            area="Istanbul",
            destination=None,
            date="2027-01-05",
            time="19:00",
            people=2,
            locale="en",
            days=1,
        )
        res = vacancy(args, catalog=cat)
        self.assertTrue(res["available"])
        self.assertEqual(res["availability_status"], "available")
        self.assertEqual(res["matches"][0]["available_times"], ["12:00", "19:00", "20:30"])
        self.assertFalse(any(c.startswith("dir:") for c in calls))

    def test_default_transport_uses_web_page_and_rejects_html_on_avail(self):
        c = client.ReztoranClient(cache=None)
        with patch("tabetai.providers.clients.reztoran.web.page", return_value="<html>blocked</html>") as m_fetch, \
             patch("tabetai.providers.transport.web.limited") as m_limited:
            with self.assertRaises(Exception):
                c.fetch_availability("https://widget.reztoran.com/v2/api/X/availability", date="2027-01-05", people=2)
            m_fetch.assert_called_once()
            m_limited.assert_called_once_with("reztoran")
