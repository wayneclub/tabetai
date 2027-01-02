"""Hard gates for the opt-in ordinary page, not provider availability claims."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from tabetai.application.recommendation.context import ContextRanking
from tabetai.application.recommendation.context_query import original_query
from tabetai.providers.registry import owner
from tabetai.application.recommendation.flexible import complete_leads, eligible_same_pool, distinct_same_pool
from tabetai.domain.context_evidence import native_locality
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import ifoodie, naver, opentable, tabelog
from tabetai.providers.markets import resolve_destination, verified_context_scope


def venue(i, **kw):
    ident = str(1000+i)
    return {**dict(id=ident, provider="opentable", name=f"Example {i}",
                   url=f"https://www.opentable.com/restaurant/profile/{ident}",
                   rating=4.9, reviews=350, cuisine="American", market="US"),
            **native_locality("opentable", ident, "restaurant.address",
                              city="Los Angeles", region="CA", country="US"), **kw}


class FakeCatalog:
    restaurant_id = staticmethod(opentable.restaurant_id)
    times_near_hour = True

    def __init__(self, rows=None):
        self.rows = rows if rows is not None else [venue(i) for i in range(9)]
        self.queries, self.reads, self.slots = [], [], []
        self.times = ["12:00", "12:30"]
        self.fact = lambda r: {"id": r["id"], "provider": "opentable", "name": r["name"]}
        self.refused = False

    def context_directory_page(self, query):
        self.queries.append(query)
        return self.rows

    def context_lead_detail(self, row, locale):
        self.reads.append(row["id"])
        return self.fact(row)

    def availability_slots(self, row, date, people, locale, time):
        self.slots.append((row["id"], date, people, locale, time))
        return self.times


def setup(*, catalog=None, before=(), same_pool=(), selected=True, **fields):
    data = dict(market="US", destination=resolve_destination("Los Angeles", "US"),
                area="Los Angeles", people_assumed=True, people=2, genre=None, keyword=None,
                dish=[], date=None, time=None, meal=None, budget=None, now=False, locale="en",
                limit=5, available_only=False, confirmed_only=False)
    args = NS(**{**data, **fields})
    scope = verified_context_scope("Los Angeles", "US")
    ranker = ContextRanking(args, None, mode="ordinary", scope=scope, resolver=verified_context_scope,
                            selection={} if selected else None, selection_source="chosen_direction",
                            required_genre=args.genre, flexible=True)
    ranker.ordinary_query = original_query(args)
    catalog = catalog if catalog is not None else FakeCatalog()
    run = NS(args=args, context_ranker=ranker, selector=False, chosen=False, catalog=catalog, others=None, source_owner=owner)
    candidates = NS(summary={"discovery": {}, "reviews_threshold_used":100, "rating_threshold_used":3.5},
                    reader=NS(causes={}), primary_name="opentable", pool_all=list(before))
    return run,candidates,NS(context_alternatives=list(same_pool))


def filled(case, confirmed=0):
    run,candidates,selection=case
    complete_leads(run,candidates,selection,confirmed)
    return selection.context_alternatives,candidates.summary["discovery"].get("context_fallback", {})


class GeneralDirectoryGateTest(TestCase):
    def test_already_checked_leads_cannot_bypass_ordinary_gates_or_duplicate_cards(self):
        for settings in (dict(confirmed_only=True), dict(budget=12), dict(allergy="peanuts"),
                         dict(available_only=True), dict(min_reviews=1000)):
            run,candidates,_=setup(**settings)
            self.assertFalse(eligible_same_pool(run,candidates,venue(0),{"id":"1000"},None),settings)
            self.assertEqual(run.catalog.queries,[])
        a,b=venue(0),venue(1)
        self.assertEqual(distinct_same_pool([(a,{})],[(a,a,{}),(b,b,{}),(b,b,{})]),[b])

    def test_no_implicit_meal_party_holiday_or_slot_and_early_stop(self):
        run,candidates,selection=setup()
        leads,audit=filled((run,candidates,selection))
        query,=run.catalog.queries
        self.assertEqual((query.pages,query.start_page,query.area,query.market),(1,1,"Los Angeles","US"))
        self.assertEqual((query.keyword,query.dish,query.people,query.meal,query.vacancy_date,query.vacancy_time),
                         (None,(),None,None,None,None))
        self.assertEqual([len(leads),audit["directory_calls"],audit["detail_checks"],len(run.catalog.slots)],[3,1,3,0])
        self.assertTrue(all(x["requires_restaurant_confirmation"] for x in leads))

    def test_no_search_if_full_strict_named_or_hard_constraints(self):
        for fields,total,base in (({},5,()),({},0,({"name":"A"},{"name":"B"},{"name":"C"})),
                                  ({"allergy":"peanuts"},0,()),({"avoid":"bacon"},0,()),
                                  ({"confirmed_only":True},0,()),({"keyword":"Sushi"},0,()),
                                  ({"dish":["Soup"]},0,()),({"available_only":True},0,()),
                                  ({"prefer_vegetarian":True},0,())):
            with self.subTest(fields=fields,confirmed=total):
                case=setup(same_pool=base, **fields)
                filled(case,total)
                self.assertEqual(case[0].catalog.queries,[])
        for selected,flex in ((False,True),(True,False)):
            case=setup(selected=selected)
            case[0].context_ranker.flexible=flex
            self.assertEqual(filled(case),([],{}))
            self.assertEqual(case[0].catalog.queries,[])

    def test_skip_paused_and_stop_partial_on_refusal(self):
        for where in ("provider","primary discovery","after first detail"):
            with self.subTest(where=where):
                case=setup()
                cat=case[0].catalog
                if where=="provider":
                    cat.refused=True
                elif where=="primary discovery":
                    case[1].summary["discovery"]["page_history"]=[{"stop_reason":"failed"}]
                else:
                    def read(row):
                        if row["id"]=="1001":
                            raise HTTPError(row["url"],429,"rate limited",None,None)
                        return {"id":row["id"]}
                    cat.fact=read
                leads,audit=filled(case)
                self.assertEqual(leads,[])
                self.assertEqual(audit["status"],"source_unavailable")
                self.assertEqual(len(cat.queries),int(where=="after first detail"))
                self.assertEqual(len(cat.reads),2 if where=="after first detail" else 0)

    def test_dedupe_identity_and_refuse_off_source_url_before_detail(self):
        previous=venue(0)
        cat=FakeCatalog([previous, venue(1,url="https://other.invalid/restaurant/profile/1001"),
                venue(2,url=venue(3)["url"]),venue(4),venue(4),venue(5),venue(6)])
        case=setup(catalog=cat, before=[previous], same_pool=[{"name":"Same pool existing"}])
        leads,audit=filled(case,1)
        self.assertEqual(cat.reads,["1004","1005"])
        self.assertEqual([v["name"] for v in leads],["Same pool existing","Example 4","Example 5"])
        self.assertEqual(audit["accepted"],2)

    def test_closed_expensive_unknown_location_threshold_and_slot_gates(self):
        # These are five different observed branches plus an eligible sixth;
        # the latter must NOT be read when the verification budget runs out.
        rows=[venue(0,price_text="$31 to $50"), venue(1,_branch_locality=None),
              venue(2,reviews=20),venue(3),venue(4),venue(5)]
        for r in rows[1:]:
            r["price_text"]="$10 to $20"
        cat=FakeCatalog(rows)
        cat.times=["13:00"]
        cat.fact=lambda row: {"id":row["id"],"name":"Closed permanently (Permanently closed)"} if row["id"]=="1003" else {"id":row["id"]}
        case=setup(catalog=cat, budget=25, people_assumed=False, people=4,
                   date="2027-01-05",time="12:00",available_only=True,min_reviews=100)
        leads,audit=filled(case)
        self.assertEqual(leads,[])
        self.assertEqual(cat.reads,[str(1000+i) for i in range(5)])
        self.assertEqual(cat.slots,[("1004","2027-01-05",4,"en","12:00")])
        self.assertEqual(audit["detail_checks"],5)

    def test_empty_or_mismatched_detail_never_confirms_a_listing(self):
        for detail in ({}, {"id": None, "name": "Looks plausible"}, {"id": "other"}):
            with self.subTest(detail=detail):
                cat = FakeCatalog()
                cat.fact = lambda row: detail
                leads, audit = filled(setup(catalog=cat))
                self.assertEqual(leads, [])
                self.assertEqual((audit["detail_checks"], audit["excluded"]["request_gate_failed"]), (5, 5))

    def test_empty_tabelog_profile_cannot_reuse_requested_id(self):
        cat = tabelog.TabelogCatalog()
        with patch.object(cat, "detail", return_value={"id": "123", "name": None}):
            self.assertFalse(cat.context_lead_detail({"url": "https://tabelog.com/test/123/"}, "en")["_source_profile_verified"])

    def test_exact_requested_party_and_time_keep_only_explicit_slot(self):
        cat=FakeCatalog()
        case=setup(catalog=cat,people_assumed=False, people=3, date="2027-01-05",
                   time="12:30",available_only=True)
        leads,audit=filled(case)
        self.assertEqual(len(leads),3)
        self.assertEqual(cat.slots,[(str(1000+i),"2027-01-05",3,"en","12:30") for i in range(3)])
        self.assertTrue(all("available_times" not in lead for lead in leads))
        self.assertEqual(audit["slot_checks"],3)

    def test_now_unknown_no_leads_and_explicit_genre_not_relaxed(self):
        for settings in (dict(now=True,date="2027-01-05",time="12:30"),
                         dict(genre="sushi")):
            with self.subTest(settings=settings):
                case=setup(**settings)
                leads,audit=filled(case)
                self.assertEqual(leads,[])
                self.assertEqual(audit["detail_checks"],5)
                self.assertEqual(case[0].catalog.queries[0].genre,settings.get("genre"))


class NativeDirectoryDispatchTest(TestCase):
    def test_native_directories_under_budget(self):
        japan=tabelog.TabelogCatalog()
        with patch.object(japan,"_search",return_value={"results":[]}) as read:
            japan.context_directory_page(SearchQuery(market="JP",area="Tokyo"))
            self.assertEqual(read.call_count,1)
            with self.assertRaises(ValueError):
                japan.context_directory_page(SearchQuery(market="JP",area="NoSuchFixtureDistrict"))
            self.assertEqual(read.call_count,1)
        korea=naver.NaverCatalog()
        with patch.object(naver.client,"list_restaurants",return_value={}) as read, \
             patch.object(naver.client,"list_restaurant_pages",side_effect=AssertionError("unexpected multi-page list")):
            korea.context_directory_page(SearchQuery(market="KR",area="Seoul",sort="rating",min_rating=4.3))
            self.assertEqual(read.call_count,1)
        taiwan=ifoodie.IFoodieCatalog()
        with patch.object(ifoodie.client,"explore",return_value={"restaurants":[]}) as read:
            taiwan.context_directory_page(SearchQuery(market="TW",area="台北",genre="sushi"))
            self.assertEqual(read.call_count,1)
            self.assertEqual(read.call_args.kwargs["offset"],0)
            self.assertTrue(read.call_args.kwargs["query"])

    def test_opentable_ordinary_detail_does_not_follow_external_menu(self):
        row = venue(1)
        adapter = opentable.OpenTableCatalog()
        session = NS(fetch_text=lambda *args:(row["url"],"<html></html>"))
        with patch.object(opentable.browser_http,"get_session",return_value=session), \
             patch.object(opentable,"parse_profile_html",return_value={"id":row["id"]}), \
             patch.object(opentable,"parse_menus",return_value={"official_menu_url":"https://example.invalid/menu"}), \
             patch.object(opentable,"_with_catalog_menu",side_effect=AssertionError("off-provider detail")):
            info=adapter.context_lead_detail(row,"en")
            self.assertTrue(info["_source_profile_verified"])

    def test_opentable_non_latin_query_never_uses_google_or_second_implicit_directory(self):
        adapter=opentable.OpenTableCatalog(places=lambda *args: self.fail("Places not allowed"))
        query=SearchQuery(market="US",area="洛杉磯")
        adapter._directory_centers[(query.area,query.market)]={"lat":34.05,"lng":-118.25}
        with patch.object(opentable,"_area_center",side_effect=AssertionError("unexpected geocode")), \
             patch.object(opentable,"_area_word",side_effect=AssertionError("unexpected translated geocode")), \
             patch.object(adapter,"_named",side_effect=AssertionError("unexpected autocomplete")), \
             patch.object(adapter,"_listing_payload",return_value={"data":{"restaurantSearchV2":{"searchResults":{"restaurants":[]}}}}) as read:
            self.assertEqual(adapter.context_directory_page(query),[])
            self.assertEqual(read.call_count,1)
            self.assertEqual(read.call_args.args[0]["originalTerm"],"洛杉磯")
            with self.assertRaises(ValueError):
                adapter.context_directory_page(replace(query,area="Other"))
            self.assertEqual(read.call_count,1)
