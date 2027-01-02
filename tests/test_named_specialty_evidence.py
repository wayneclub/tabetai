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
        self.assertEqual(go([{**peer, "address": "154 Sample Road"}]), (None, None, False))
        self.assertEqual(go([peer, {**peer, "id": "200"}]), (None, None, False))
        self.assertEqual(go([{**peer, "menu_scope": "recommended_items"}]), (None, None, False))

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
