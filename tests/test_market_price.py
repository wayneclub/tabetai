"""Only comparable, bounded local budgets can affect shadow scores."""
from pathlib import Path
import sys
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.market_directory import MARKET_DIRECTORY
from tools.market_price import normalize_price
from tools.price_trials import advantage, component


class MarketPriceTests(TestCase):
    def test_host_and_summary_use_decisive_local_bounds_or_a_course(self):
        from tabetai.domain.spend import budget_observation

        for market, (_, currency) in MARKET_DIRECTORY.items():
            with self.subTest(market=market):
                for label, expected in (("30–40", 40), ("30–50", None), ("41–50", 41)):
                    row = dict(provider="opentable", price_text=f"{currency} {label}")
                    spend, price = budget_observation(row, "dinner", market, 40)
                    self.assertEqual((spend.currency, price), (currency, expected))
        row = dict(provider="chope", price_text="$$$$$")
        for course, expected in ((None, None), (dict(source="menu_fallback", price_jpy=15), None),
                                 (dict(source="online_course", price_jpy=35), 35)):
            self.assertEqual(budget_observation(row, "dinner", "SG", 40, course)[1], expected)

    def test_directory_and_mismatches(self):
        for country, (_, code) in MARKET_DIRECTORY.items():
            with self.subTest(country=country):
                price = normalize_price(dict(price_text=f"{code} 100–200"), country, provider="opentable")
                self.assertEqual((price.currency, price.estimate), (code, 150))
                foreign = "GBP" if code != "GBP" else "JPY"
                self.assertIsNone(normalize_price(dict(price_text=foreign+" 200"), country,
                                                  provider="opentable").estimate)
        for country, label in [("AU", "$31–50"), ("HK", "US$100"), ("DE", "€21.00"),
                               ("GB", "£12–10"), ("US", "USD0"), ("XX", "$100")]:
            self.assertIsNone(normalize_price(dict(price_text=label), country, provider="opentable").estimate)

    def test_meal_and_bounds(self):
        for src in ("tabelog", "tablecheck", "ikyu", "hotpepper", "omakase"):
            row = dict(provider=src, budget_lunch="￥1,000～￥1,999", budget_dinner="JPY 9,000")
            self.assertEqual(normalize_price(row, "JP", "lunch").estimate, 1499.5)
            self.assertEqual(normalize_price(row, "JP", "dinner").estimate, 9000)
            self.assertIsNone(normalize_price(row, "TW", "lunch").estimate)
            del row["budget_lunch"]
            self.assertIsNone(normalize_price(row, "JP", "lunch").estimate)
        for src, market, label, expected in [
            ("ifoodie", "TW", "TWD 250", 250), ("inline", "TW", "TWD 800-1600", 1200),
            ("openrice", "HK", "$101-200", 150.5), ("wongnai", "TH", "฿101 - 250", 175.5),
            ("openrice", "HK", "Below $50", None), ("openrice", "HK", "Above $800", None),
            ("tripadvisor", "US", "$$ - $$$", None), ("yelp", "US", "$$", None)]:
            self.assertEqual(normalize_price(dict(provider=src, price_range=label), market).estimate, expected)
        for market, label, amount in [("DK", "kr.200–400", 300), ("CZ", "Kč300–800", 550),
                                      ("NZ", "NZ$21–50", 35.5), ("VN", "₫500000–1200000", 850000),
                                      ("GB", "£41+", None), ("AT", "≤€30", None)]:
            self.assertEqual(normalize_price(dict(price_text=label), market, provider="opentable").estimate, amount)

    def test_single_band_endpoint_is_not_exact_spend(self):
        self.assertEqual(normalize_price(dict(price_text="Kč1500"), "CZ",
                                         provider="opentable").kind, "boundary")

    def test_no_menu_or_ordinal_leak(self):
        for src in ("naver", "kakao", "catchtable"):
            self.assertIsNone(normalize_price(dict(price_text="10,000–30,000 KRW", price=10000),
                                              "KR", provider=src).estimate)
        self.assertIsNone(normalize_price(dict(price_range_id=2), "US", provider="resy").estimate)
        self.assertEqual(normalize_price(dict(guest_price_text="£10–20"), "GB",
                                         provider="google_maps").estimate, 15)

    def test_symmetric_monotone_price_response(self):
        for mode in ("mid", "log2", "log5", "log10"):
            scores = [advantage(p, [100]*8, mode) for p in (50, 80, 100, 120, 150)]
            self.assertEqual(scores, sorted(scores, reverse=True))
            self.assertEqual(scores[2], .5)
            self.assertAlmostEqual(scores[0]+advantage(200, [100]*8, mode), 1)
            self.assertEqual(advantage(None, [100], mode), .5)
            self.assertEqual(component({"reputation": {"rating": None}}, None, [], mode), 7)

    def test_overlap_and_budget_certainty_are_separate(self):
        for label, expected, keep in [
            ("≤$30", 30, True), ("$31–50", None, True), ("$51+", 51, False),
            ("$25+", None, True), ("≤$20", 20, False), ("$$", None, True),
            ("$0", None, True), ("$20–10", None, True)]:
            p = normalize_price({"price_text": label}, "US", provider="opentable")
            self.assertEqual(p.budget_price(40), expected, label)
            self.assertEqual(p.overlaps(25, 40), keep, label)

    def test_meal_currency_group_and_floor(self):
        from tabetai.domain.values import budget_midpoint
        for label in ("〜3,000円", "JPY 1,200+", "0円〜5,000円"):
            self.assertIsNone(budget_midpoint(label))
        for basis, expected in (("person", 31.67), ("from", None), ("group", None)):
            row = dict(provider="hungry_hub", price_amount=31.67, price_basis=basis, currency="SGD")
            self.assertEqual(normalize_price(row, "SG").estimate, expected)
            self.assertIsNone(normalize_price(row, "MY").estimate)
        row = dict(provider="catchtable", price_lunch=(10000, 20000), price_dinner=(50000, None))
        self.assertEqual(normalize_price(row, "KR", "lunch").estimate, 15000)
        self.assertEqual(normalize_price(row, "KR", "dinner").low, 50000)
        self.assertEqual(normalize_price(dict(price_range="มากกว่า 1,000 บาท"), "TH", provider="wongnai").low, 1000)

    def test_every_discovery_route_preserves_unknown_prices(self):
        from tabetai.providers.markets import route
        for market in MARKET_DIRECTORY:
            for provider in route(market, "discover").direct:
                p = normalize_price({"price": 500, "reviews": 100}, market, "lunch", provider)
                self.assertIsNone(p.budget_price(50), (market, provider))
                self.assertTrue(p.overlaps(1, 50))

    def test_unknown_and_open_budget_do_not_claim_fit(self):
        from argparse import Namespace
        from tabetai.application.recommendation.plan import RecommendationPlan
        from tabetai.domain.ranking import _score_parts
        args = Namespace(meal="lunch", time=None, market="JP", budget=2000, genre=None)
        plan = RecommendationPlan(True, "lunch", 2000, False, 1, 5, 5, 10, market="JP")
        def parts(text):
            row = dict(provider="tablecheck", budget_lunch=text)
            return plan.budget_rank(row), _score_parts(row, args)["price_value"]
        self.assertEqual(parts("JPY 1,000+"), parts(None))
        self.assertEqual(parts("JPY 1,000 - JPY 3,000"), parts(None))
        self.assertEqual(parts("≤JPY 2,000")[0], 0)
        self.assertGreater(parts("JPY 2,000")[1], parts(None)[1])

    def test_search_keeps_unknown_and_overlapping_prices(self):
        from types import SimpleNamespace
        from tabetai.domain.spend import filter_search
        options = SimpleNamespace(market="HK", provider="openrice", budget_min=100, budget_max=200)
        rows = [{"price_range": text} for text in ("Below $80", "$80-120", "Above $300", None)]
        result = filter_search({"results": rows}, options)
        self.assertEqual(result["results"], [rows[1], rows[3]])
        self.assertEqual((result["count"], result["budget_currency"]), (2, "HKD"))

    def test_budget_warning_uses_local_currency_for_every_language(self):
        from types import SimpleNamespace
        from tabetai.presentation.muse.common import over_budget_text
        from tabetai.presentation.muse.compare import _over_budget
        for code, (_, currency) in MARKET_DIRECTORY.items():
            args = SimpleNamespace(market=code, budget=20, lang="zh-TW")
            amount = _over_budget(args, {"budget_evidence": {"currency": currency, "low": 31.25}})
            self.assertEqual(amount, 11.25)
            from tabetai.presentation.muse.common import _CURRENCY_SIGNS
            self.assertIn(_CURRENCY_SIGNS.get(currency, currency + " ") + "11.25",
                          over_budget_text(args, amount))
        for lang in ("zh-TW", "zh-CN", "ja", "en", "ko"):
            message = over_budget_text(SimpleNamespace(market="SG", lang=lang), 10)
            self.assertIn("S$10", message)
            self.assertNotIn("¥", message)

    def test_detail_budget_changes_only_its_own_assessment(self):
        from tabetai.domain.spend import with_detail_price
        original = {"provider": "google_maps", "market": "HK"}
        detail = {"guest_price_text": "HK$250–300"}
        updated = with_detail_price(original, detail, "HK", "lunch")
        self.assertEqual(normalize_price(updated, "HK").budget_price(200), 250)
        self.assertIsNone(normalize_price(original, "HK").estimate)
        for fields in ({"provider": "other"}, {"market": "US"}, {"_enrich_failed": True}):
            self.assertIs(with_detail_price(original, dict(detail, **fields), "HK", "lunch"), original)
        self.assertIsNone(normalize_price(with_detail_price({"provider": "tripadvisor"}, detail, "HK", "lunch"),
                                          "HK").estimate)
        for source, field, text, price in (
            ("google_maps", "guest_price_text", "Rp 200–225K", 212500),
            ("chope", "price_range", "$$ (Rp 100.000 - 250.000)", 175000),
        ):
            self.assertEqual(normalize_price({field: text}, "ID", provider=source).estimate, price)

    def test_budget_display_uses_same_meal_as_ranking(self):
        from types import SimpleNamespace
        from tabetai.domain.ranking import visit_budget
        args = SimpleNamespace(meal=None, time=None, budget=3000)
        row = dict(budget_lunch="JPY 1,000", budget_dinner="JPY 4,000")
        self.assertEqual(visit_budget(row, args), "JPY 1,000")
        args.time = "19:00"
        self.assertEqual(visit_budget(row, args), "JPY 4,000")
        self.assertIsNone(visit_budget({"budget_lunch": "JPY 1,000"}, args))
