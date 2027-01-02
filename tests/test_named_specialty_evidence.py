"""Strict menu provenance, community item isolation and same-branch controls."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from tabetai.application.recommendation.named import _official_title, _supplement, public_specialty
from tabetai.application.search.dish import BranchMenuProof, direct_named_title, named_food_evidence
from tabetai.domain.context_evidence import native_menu_title
from tabetai.providers.adapters import tabelog
from tabetai.providers.clients.ifoodie import restaurant_url

from test_ifoodie import SAMPLE_ID, SAMPLE_URL, _fake_opener
from tabetai.providers.adapters.ifoodie import IFoodieCatalog


class NamedEvidenceTest(TestCase):
    def setUp(self):
        self.args = SimpleNamespace(area="台南", market="TW", date=None, time=None, people=2, meal=None,
                                    destination=None, locale="tw")
        self.row = dict(provider="google_maps", id="branch101", url="https://maps.google.com/?cid=123",
                        name="Sample Kitchen", address="152 Sample Road", official_url="https://sample.example/")
        self.site = "https://sample.example/menu"
        self.names = ("芒果冰",)

    def test_no_inferred_match_can_prove_title(self):
        info = {**self.row, "_branch_match": {"basis": "menu", "item": "芒果冰"},
                "food_match": {"basis": "item", "item": "芒果冰"}, "keyword": "芒果冰", "dish_listed": True,
                "reviews_recent": [{"excerpt": "芒果冰"}], "menu_photos": [self.site], "menu_scope": "courses_and_menu"}
        for key in ("description", "section", "name"):
            with self.subTest(key=key):
                self.assertIsNone(named_food_evidence(self.row, {**info, "menu": [{key: "芒果冰"}]},
                                  self.names, args=self.args))
        for source in ("review", "delivery", "order_menu", "dish_hint", "recommended_item"):
            self.assertIsNone(_official_title(self.row, info, {"menu_scope": "official_items",
                "official_menu_url": self.site, "menu": [{"name": "芒果冰", "source": source, "source_url": self.site}]},
                self.names, self.args))

    def test_menu_with_wrong_visit_or_untrusted_url_never_becomes_proof(self):
        self.args.date, self.args.time = "2027-01-03", "19:00"
        def hit(**item):
            return _official_title(self.row, self.row, {"menu_scope": "official_items", "official_menu_url": self.site,
                "menu": [{"name": "芒果冰", "source_url": self.site, **item}]}, self.names, self.args)
        self.assertEqual(hit()["source_provider"], "official")
        for bad in ({"source_url": "https://other.example/menu"}, {"sold_out": True}, {"serving": False},
                    {"name": "不含芒果冰"}, {"min_people": 3}, {"meal": "lunch"},
                    {"date_ranges": [["2027-02-01", "2027-03-01"]]}):
            with self.subTest(item=bad):
                self.assertIsNone(hit(**bad))
        proof = BranchMenuProof(BranchMenuProof.branch(self.row), BranchMenuProof.criteria(self.args, self.names),
                                "芒果冰", "official")
        self.assertTrue(proof.valid_for(self.row, self.args, self.names))
        self.assertFalse(proof.valid_for({**self.row, "id": "other"}, self.args, self.names))
        self.assertFalse(proof.valid_for(self.row, self.args, ("草莓",)))
        self.args.date = "2027-02-01"
        self.assertFalse(proof.valid_for(self.row, self.args, self.names))

    def test_exact_native_japanese_menu_at_same_branch_only(self):
        self.args.area, self.args.market = "Tokyo", "JP"
        url = "https://tabelog.com/tokyo/A1301/A130101/13012345/"
        row = dict(provider="tabelog", id="13012345", name="Fixture", url=url)
        parsed = tabelog.parse_menu('<div class="rstdtl-menu-lst__info-inner"><h3 class="rstdtl-menu-lst__menu-title">'
                                   'お雑煮</h3>JPY 600</div>', source_url=url+"dtlmenu/")
        hit = direct_named_title(row, {**row, "menu": parsed}, ("お雑煮",), args=self.args)
        self.assertEqual((hit["printed_title"], hit["source_provider"]), ("お雑煮", "tabelog"))
        self.assertIsNone(direct_named_title(row, {**row, "menu": parsed}, ("草莓",), args=self.args))
        self.assertIsNone(direct_named_title({**row, "id": "13099999"},
                                             {**row, "menu": parsed}, ("お雑煮",), args=self.args))

    def test_public_marker_binds_independent_printed_title_and_native_branch(self):
        adapter = IFoodieCatalog(opener=_fake_opener())
        page = adapter.named_specialty_page({"url": SAMPLE_URL}, "tw")
        names = ("清燉牛肉麵",)
        self.assertEqual(public_specialty(page, page, names, self.args)["url"], restaurant_url(SAMPLE_ID))
        self.assertIsNone(direct_named_title(page, page, names, args=self.args))
        for item in ({**page["menu"][0], "name": "草莓"}, {"name": "草莓", "source_item_id": "1234"},
                     {**page["menu"][0], "name_original": "草莓"}):
            self.assertIsNone(public_specialty(page, {**page, "menu": [item]}, ("草莓",), self.args))
        self.assertIsNone(public_specialty(page, {**page, "menu_scope": "dish_hints"}, names, self.args))
        self.assertIsNone(public_specialty({**page, "id": "c"*24}, page, names, self.args))

    def test_cross_catalog_matching_needs_nonconflicting_branch_and_native_title(self):
        self.args.area, self.args.market = "Los Angeles", "US"
        other = {"provider": "opentable", "id": "100", "name": "Sample Kitchen", "address": "152 Sample Road",
                 "telephone": "5551234567", "geo": {"lat": 34.0, "lng": -118.1},
                 "url": "https://www.opentable.com/r/sample", "market": "US"}
        self.row.update(geo=other["geo"], telephone=other["telephone"], market="US")
        dish = {"name_original": "Strawberry Pie", **native_menu_title("opentable", "100",
                "restaurantProfile.menus.menuData", "Strawberry Pie")}
        peer = {**other, "menu_status": "loaded", "menu": [dish]}
        ready = Mock()
        job = SimpleNamespace(args=self.args, run=SimpleNamespace(others=ready, catalog=None), links={})
        def go(pages):
            ready.ready_matches.return_value = pages
            return _supplement(job, self.row, self.row, ("Strawberry Pie",), None, allow_read=False, allow_native=False)
        self.assertEqual(go([peer])[0]["source_provider"], "opentable")
        self.assertEqual(go([{**peer, "address": "154 Sample Road"}]), (None, None, []))
        self.assertEqual(go([peer, {**peer, "id": "200"}]), (None, None, []))
        self.assertEqual(go([{**peer, "menu_scope": "recommended_items"}]), (None, None, []))

    def test_independent_nested_same_branch_closure_vetoes_verified_and_advisory(self):
        from tabetai.application.recommendation.named import separate
        args = self.args
        args.budget, args.dish, args.limit = None, self.names, 3
        for proof in ("verified", "community"):
            for nested in ({"google": {"closed":"temporarily closed"}},
                           {"counterpart_hours":[{"provider":"inline","hours":"永久歇業"}]}):
                with self.subTest(proof=proof,nested=nested):
                    if proof == "verified":
                        row = self.row
                        info = {**row, "menu_scope":"official_items","menu_source":"official_menu",
                                "official_menu_url":self.site,
                                "menu":[{"name":"芒果冰","source":"official_menu","source_url":self.site}]}
                        self.assertIsNotNone(direct_named_title(row, info, self.names, args=args))
                    else:
                        page = IFoodieCatalog(opener=_fake_opener()).named_specialty_page({"url":SAMPLE_URL},"tw")
                        row = info = {k: v for k, v in page.items() if k != "_branch_locality"}
                        args.dish = ("清燉牛肉麵",)
                        self.assertIsNotNone(public_specialty(row, info, args.dish, args))
                    job = SimpleNamespace(args=args,enriched=[(row, {**info, **nested}, None)],
                                          candidates=SimpleNamespace(summary={"discovery":{}}),
                                          run=SimpleNamespace(context_ranker=None))
                    self.assertEqual(separate(job), [])
                    self.assertEqual(job.candidates.summary["named_food_advisories"], [])
                    counts = job.candidates.summary["discovery"]["named_food_evidence_counts"]
                    self.assertEqual(counts["rejected_hard_condition"], 1)

    def test_public_dish_cannot_drop_its_native_service_conditions(self):
        from tabetai.providers.adapters.ifoodie import _normalize_dish
        from hashlib import sha256
        args = self.args
        args.budget, args.date, args.time, args.meal = 250, "2027-01-05", "12:00", "lunch"
        row = {"id":SAMPLE_ID, "url":SAMPLE_URL, "name":"Sample", "provider":"ifoodie"}
        def lead(**terms):
            item = _normalize_dish({"id":"1","name":"芒果冰","price":120,**terms})
            item["_native_public_specialty"] = {"branch":SAMPLE_ID,"source":"restaurant.dish.name",
                "item":"1","title_sha256":sha256("芒果冰".encode()).hexdigest()}
            return public_specialty(row, {**row, "menu_scope":"recommended_items", "menu":[item]}, self.names, args)
        self.assertTrue(lead(min_people=2, date_ranges=[["2027-01-03", "2027-01-06"]]))
        for bad in ({"price":5000}, {"min_people":8}, {"min_people":"unknown"}, {"max_people":1},
                    {"weekdays":[6]}, {"meal":"dinner"}, {"end_time":"11:00"},
                    {"date_ranges":[["2027-02-01","2027-03-31"]]}, {"date_ranges":["bad"]}):
            with self.subTest(terms=bad):
                self.assertIsNone(lead(**bad))


class NamedListingSchedulerTest(TestCase):
    def test_native_hints_are_query_bound_and_ignore_review_text(self):
        from tabetai.domain.named_listing import listing_hint, priority
        wanted = ("Mango ice",)
        stale = listing_hint("strawberry", 2, ["Strawberry cake"])
        bound = listing_hint("Mango ice", 17, ["Mango ice with fruit"])
        row = {"name": "Fixture 17", "_named_listing": stale,
               "reviews_recent": [{"excerpt": "Mango ice", "author": "Mango ice"}]}
        self.assertEqual(priority(row, wanted)[2], "no_query_signal")
        self.assertEqual(priority({**row, "_named_listing": bound}, wanted), (0, 17, "listed_dish_hint"))
        self.assertEqual(priority({**row, "name": "Mango Ice Corner"}, wanted)[2], "branch_name_hint")
        later = listing_hint("Mango ice", 18, [])
        self.assertEqual(priority({**row, "_named_listing": later}, wanted), (4, 18, "native_query_order"))
        self.assertNotIn("fruit", repr(bound))

    def test_explicit_terminal_refusal_is_not_retried_as_missing_evidence(self):
        from urllib.error import HTTPError
        from tabetai.application.recommendation.named import _native_probe
        from unittest.mock import Mock
        row = {"provider": "ifoodie", "id": SAMPLE_ID, "url": SAMPLE_URL}
        job = SimpleNamespace(args=SimpleNamespace(locale="tw"))
        read = Mock(side_effect=HTTPError(SAMPLE_URL, 429, "rate limit", {}, None))
        probe = _native_probe(job, row, ("Mango ice",), None, read)
        with self.assertRaises(HTTPError):
            probe.run({})
        read.assert_called_once()


    def test_malformed_native_id_cannot_attest_a_title(self):
        from tabetai.providers.adapters.ifoodie import _normalize_dish
        for invalid in (None, [], True, -1, "", " ", " field ", "bad\nvalue", "x" * 129):
            self.assertNotIn("source_item_id", _normalize_dish({"name": "Mango ice", "id": invalid}))


class PublicTitleCompositionTest(TestCase):
    def test_approved_lexical_identity_suffix_not_an_arbitrary_substring(self):
        from tabetai.domain.context_evidence import menu_matches
        from tabetai.application.recommendation.named_public_title import public_title_matcher
        from tabetai.storage.food_repository import FoodRepository
        repo = FoodRepository()
        self.assertEqual(repo.resolve_identity("芒果冰")[0]["id"], repo.resolve_identity("芒果雪花冰")[0]["id"])
        original = "銅鍋芒果雪花冰"
        self.assertFalse(menu_matches(original, {"芒果雪花冰": "requested"}))
        check = public_title_matcher(("芒果冰",))
        for title in (original, "铜锅芒果雪花冰", "招牌芒果雪花冰", "芒果冰"):
            self.assertTrue(check.matches(title), title)
        for title in ("紅豆牛奶雪花冰", "紅豆芒果牛奶", "芒果牛奶", "芒果冰淇淋", "芒果雪花冰淇淋",
                      "芒果味雪花冰", "無芒果雪花冰", "銅鍋不含芒果雪花冰", "其他料理芒果雪花冰",
                      "招牌大份銅鍋芒果雪花冰", "芒果雪花冰風味糖"):
            self.assertFalse(check.matches(title), title)

    def test_numbered_ingredient_titles_require_positive_native_words(self):
        from tabetai.application.recommendation.named_public_title import public_title_matcher
        check = public_title_matcher(("草莓",))
        for title in ("101草莓塔", "101 草莓塔", "草莓蛋糕", "招牌101草莓塔"):
            self.assertTrue(check.matches(title), title)
        for title in ("10101草莓塔", "秘製101草莓塔", "101無草莓塔", "101不含草莓塔",
                      "101草莓風味塔", "101草莓味塔", "新鮮 草莓味塔", "草莓塔 無草莓", "草莓香精", "101芒果塔"):
            self.assertFalse(check.matches(title), title)
        # There are two distinct stored canonical identities. Do not select
        # a seemingly plausible typed reference by lexical order.
        self.assertFalse(public_title_matcher(("牛肉麵",)).matches("牛肉麵"))
        self.assertFalse(public_title_matcher(("Mango ice",)).matches("Mango ice cream"))
        # A legitimate literal ingredient name is not itself a negation.
        fig = public_title_matcher(("無花果",))
        self.assertTrue(fig.matches("101無花果塔"))
        self.assertFalse(fig.matches("101無花果塔 無無花果"))

    def test_literal_decorated_native_title_keeps_receipt_branch_and_service_checks(self):
        from tabetai.application.recommendation.named import public_specialty
        args = SimpleNamespace(market="TW", dish=("芒果冰",), area="台南", date=None, time=None,
                               people=2, meal=None, budget=None)
        title = "銅鍋芒果雪花冰"
        from hashlib import sha256
        row = {"provider": "ifoodie", "id": SAMPLE_ID, "url": SAMPLE_URL, "name": "Fixture"}
        item = {"name": title, "source_item_id": "123",
                "_native_public_specialty": {"branch": SAMPLE_ID, "source": "restaurant.dish.name", "item": "123",
                                            "title_sha256": sha256(title.encode()).hexdigest()}}
        page = {**row, "menu_scope": "recommended_items", "menu": [item]}
        result = public_specialty(row, page, args.dish, args)
        self.assertEqual(result["printed_title"], title)
        self.assertTrue(result["requires_restaurant_confirmation"])
        self.assertIsNone(public_specialty({**row,"id":"b"*24}, page, args.dish, args))
        self.assertIsNone(public_specialty(row, {**page,"menu_scope":"dish_hints"}, args.dish, args))
        for bad in ({"sold_out":True}, {"serving":False}, {"min_people":8},
                    {"_native_public_specialty":{**item["_native_public_specialty"],"branch":"b"*24}},
                    {"source":"review"}):
            self.assertIsNone(public_specialty(row, {**page,"menu":[{**item,**bad}]}, args.dish, args))
