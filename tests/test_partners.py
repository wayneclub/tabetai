"""Pages of one known restaurant on the partner platforms of a country."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.integration.combined import OtherSources, completed, distinct
from tabetai.application.search.regional import discover_with_region
from tabetai.domain.values import small_photo
from tabetai.domain.venue import same_listing, same_phone
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import google_maps, inline, opentable, resy, yelp
from tabetai.providers.transport.errors import status_error

PLACE = {"name": "Sample Grill", "geo": {"lat": 40.71, "lng": -74.0}, "telephone": "(212) 555-0100",
         "address": "205 E Houston St, New York, NY 10002"}
ROW = {**PLACE, "url": "https://maps.example/1", "provider": "google_maps"}


class SameListingTest(TestCase):
    def test_phones_of_both_countries(self):
        self.assertTrue(same_phone("+1 (212) 555-0100", "212-555-0100"))
        self.assertFalse(same_phone("212-555-0100", "212-555-0199"))
        self.assertTrue(same_phone("+81 3-1234-5678", "03-1234-5678"))

    def test_a_street_may_be_written_short_but_not_differently(self):
        def at(address, name="Sample Grill"):
            return same_listing({"name": "Sample Grill", "address": PLACE["address"]}, {"name": name, "address": address})
        for same in ("205 E Houston St, New York", "205 East Houston Street", "205 Houston St, New York"):
            self.assertTrue(at(same), same)
        for other in ("205 W Houston St, New York", "207 E Houston St", "New York", None):
            self.assertFalse(at(other), other)
        self.assertFalse(at("205 E Houston St", "Other Diner"))


    def test_another_ending_of_the_name_needs_the_spot_and_the_phone(self):
        stk = {"name": "STK Steakhouse", "geo": PLACE["geo"], "telephone": "(312) 555-0100"}
        self.assertTrue(same_listing(stk, {**stk, "name": "STK - Chicago"}))
        self.assertFalse(same_listing(stk, {**stk, "name": "STK - Chicago", "telephone": "(312) 555-0199"}))
        self.assertFalse(same_listing(stk, {**stk, "name": "Rooftop Bar"}))


class CounterpartTest(TestCase):
    def test_a_gallery_photo_is_asked_for_in_card_size(self):
        shot = opentable._parse_gallery_photo({"url": "//resizer.otstatic.com/v3/photos/100-1"})
        self.assertEqual(shot["url"], "https://resizer.otstatic.com/v4/photos/100-1?width=640&height=360")
        self.assertEqual(small_photo(shot["url"]), "https://resizer.otstatic.com/v4/photos/100-1?width=320&height=180")

    def test_opentable_brings_rating_price_and_its_own_photos(self):
        page = """<script type="application/ld+json">{"@type": "Restaurant", "telephone": "(212) 555-0100",
            "priceRange": "$31 to $50", "aggregateRating": {"ratingValue": 4.7, "reviewCount": 900}}</script>"""
        near = {"provider": "opentable", "name": "Sample Grill - Downtown", "geo": PLACE["geo"],
                "url": "https://www.opentable.com/restaurant/profile/1001"}
        far = {**near, "geo": {"lat": 40.76, "lng": -73.97}, "url": "https://www.opentable.com/restaurant/profile/1002"}
        catalog = opentable.create_catalog()
        with (patch.object(catalog, "_named", return_value=[far, near]),
              patch.object(catalog, "photo_gallery", return_value={"photos": [{"url": "https://p.example/1", "source": "Restaurant"}]}),
              patch.object(opentable.browser_http, "get_session") as session):
            session.return_value.fetch_text.return_value = 200, page
            found = catalog.counterpart(PLACE, "US")
        self.assertEqual((found["url"], found["rating"], found["reviews"], found["price_text"], found["photo_urls"]),
                         (near["url"], 4.7, 900, "$31–50", ["https://p.example/1"]))

    def test_the_booking_link_on_google_leads_straight_to_the_page(self):
        page = """<script type="application/ld+json">{"@type": "Restaurant", "name": "%s", "telephone": "(212) 555-0100"}</script>"""
        place = {**PLACE, "opentable_url": "https://www.opentable.com/restaurant/profile/1001"}
        catalog = opentable.create_catalog()
        with (patch.object(catalog, "_named", return_value=[]) as named, patch.object(catalog, "photo_gallery", return_value={}),
              patch.object(opentable.browser_http, "get_session") as session):
            session.return_value.fetch_text.return_value = 200, page % "Sample Grill"
            self.assertEqual(catalog.counterpart(place, "US")["url"], place["opentable_url"])
            named.assert_not_called()
            session.return_value.fetch_text.return_value = 200, (page % "Other Diner").replace("0100", "0199")
            self.assertIsNone(catalog.counterpart(place, "US"))
            session.reset_mock()
            self.assertIsNone(catalog.counterpart({**PLACE, "opentable_url": "https://www.opentable.com/r/sample"}, "US"))
            session.return_value.fetch_text.assert_not_called()

    def test_resy_facts_and_seats(self):
        venue = {"id": {"resy": 7}, "name": "Sample Grill", "url_slug": "sample", "price_range_id": 3,
                 "rater": [{"name": "Resy", "score": 4.755, "scale": 5, "total": 90}], "images": ["https://image.resy.com/1"],
                 "location": {"url_slug": "new-york-ny", "latitude": 40.71, "longitude": -74.0}}
        slots = {"results": {"venues": [{"slots": [{"date": {"start": "2027-01-12 19:15:00"}}, {"date": {"start": "2027-01-12 18:00:00"}}]}]}}
        catalog, place = resy.create_catalog(), {**PLACE, "resy_url": "https://www.resy.com/cities/ny/sample"}
        with patch.object(resy.client, "venue", return_value=venue), patch.object(resy.client, "find_slots", return_value=slots):
            found = catalog.counterpart(place, "US")
            self.assertEqual((found["url"], found["rating"], found["reviews"], found["price_text"], found["geo"]),
                             ("https://resy.com/cities/new-york-ny/venues/sample", 4.8, 90, "$$$", PLACE["geo"]))
            self.assertEqual(catalog.seats(found, "2027-01-12", 2, "19:00"), ["18:00", "19:15"])
            self.assertIsNone(catalog.counterpart({**place, "name": "Other Diner"}, "US"))

    def test_price_bands(self):
        for band, text in (
            ("$50 and over", "$50+"),
            ("$30 and under", "≤$30"),
            ("$31 to $50", "$31–50"),
            ("10,001 円～", "¥10001+"),
            ("～5,000 円", "≤¥5000"),
            ("5,001～10,000 円", "¥5001–10000"),
            ("", None),
            (None, None),
        ):
            self.assertEqual(opentable.price_text(band), text)

    def test_yelp_is_proven_by_its_street(self):
        def listing(street):
            return patch.object(yelp.client, "search_businesses", return_value=[{
                "encid": "abcdefghijABCDEFGHIJ12",
                "name": "Sample Grill",
                "location": {"address": {"addressLine1": street.split(",")[0], "city": "New York"}},
            }])
        with patch.object(yelp.client, "business_list", return_value={
            "businesses": [{"encid": "abcdefghijABCDEFGHIJ12", "alias": "taste-of-japan-chicago", "name": "Sample Grill"}],
            "map": [],
        }), patch.object(yelp.client, "business_hours", return_value={"abcdefghijABCDEFGHIJ12": {"operationHours": {
                "regularHoursMergedWithSpecialHoursForCurrentWeek": [{"dayIndex": 0, "hours": ["5:00 PM - 11:00 PM"]}]}}}), \
                patch.object(yelp.client, "scrollable_photos", return_value={"abcdefghijABCDEFGHIJ12": [
                    {"photoUrl": {"url": "https://s3-media0.fl.yelpcdn.com/bphoto/a/258s.jpg"}}]}):
            with listing("205 E Houston St, New York"):
                found = yelp.create_catalog().counterpart(PLACE, "US")
                self.assertEqual((found["url"], found["hours"]),
                                 ("https://www.yelp.com/biz/taste-of-japan-chicago", "Mon 5:00 PM - 11:00 PM"))
                self.assertEqual(found["cover_urls"], ["https://s3-media0.fl.yelpcdn.com/bphoto/a/l.jpg"])
            with listing("9 Broadway, New York"):
                self.assertIsNone(yelp.create_catalog().counterpart(PLACE, "US"))

    def test_yelp_facts_without_an_address_keep_the_street_of_the_suggestion(self):
        alias, number = "taste-of-japan-chicago", "abcdefghijABCDEFGHIJ12"
        with (patch.object(yelp.client, "search_businesses", return_value=[{
                  "encid": number, "name": "Sample Grill",
                  "location": {"address": {"addressLine1": "205 E Houston St", "city": "New York"}},
              }]),
              patch.object(yelp.client, "business_list", return_value={"businesses": [], "map": []}) as listed,
              patch.object(yelp.client, "business_hours", return_value={}),
              patch.object(yelp, "_normalize_business", return_value={"provider": "yelp", "alias": alias, "name": "Sample Grill",
                           "url": f"https://www.yelp.com/biz/{alias}", "rating": 4.1, "reviews": 157, "address": None})):
            listed.return_value = {"businesses": [{"encid": number}], "map": []}
            found = yelp.create_catalog().counterpart({k: PLACE[k] for k in ("name", "address")}, "US")
        self.assertEqual((found["rating"], found["address"]), (4.1, "205 E Houston St, New York"))

    def test_resy_gives_its_link_without_a_key(self):
        place = {**PLACE, "official_url": "https://resy.com/cities/new-york-ny/venues/sample?date=2026-01-01"}
        with (
            patch.dict("os.environ", {"RESY_API_KEY": ""}),
            patch.object(resy.client, "_CACHED_WEB_KEY", None),
            patch.object(resy.client, "discover_web_api_key", return_value=None),
        ):
            found = resy.create_catalog().counterpart(place, "US")
        self.assertEqual(found["url"], "https://resy.com/cities/new-york-ny/venues/sample")
        with patch.object(resy.client, "venue", side_effect=resy.client.ResyConfigError("missing")):
            other = resy.create_catalog().counterpart({**PLACE, "resy_url": "https://resy.com/cities/new-york-ny/venues/other"}, "US")
        self.assertEqual(other["url"], "https://resy.com/cities/new-york-ny/venues/other")
        self.assertIsNone(resy.create_catalog().counterpart(PLACE, "US"))


class InlineTest(TestCase):
    PLACE = {**PLACE, "google_place_id": "ChIJsample000000000000000001"}
    SHOP = {"placeId": "ChIJsample000000000000000001", "name": "範例壽司", "bookingLink":
            "https://inline.app/booking/-SampleCompanyId:inline-live-2/-SampleBranchId", "companyId": "-SampleCompanyId:inline-live-2",
            "branchId": "-SampleBranchId", "rating": 4.2, "priceRange": {"startPrice": {"units": "800", "currencyCode": "TWD"},
                                                                         "endPrice": {"units": "1600", "currencyCode": "TWD"}},
            "photos": ["https://lh3.googleusercontent.com/grass-cs/A=s4800-w1200-h800", "https://inline.imgix.net/b.png"],
            "menus": {"default": {"00:00:00 - 23:59:59": {"galleries": [
                {"url": "https://inline.imgix.net/menus/m1.jpg", "sorting": 1},
                {"url": "https://inline.imgix.net/menus/m2.jpg", "sorting": 2},
            ]}}}}

    def page(self, **change):
        with patch.object(inline.client, "restaurant_card_preview", return_value={**self.SHOP, **change}):
            return inline.create_catalog().counterpart(self.PLACE, "TW")

    def test_the_shared_place_id_brings_link_price_and_photos_in_card_size(self):
        found = self.page()
        self.assertIn("https://inline.app/booking/", found["url"])
        self.assertEqual((found["price_text"], found["photo_urls"]), ("NT$800–1,600", [
            "https://inline.imgix.net/b.png?w=640"]))
        self.assertEqual(found["menu_photos"], [
            "https://inline.imgix.net/menus/m1.jpg", "https://inline.imgix.net/menus/m2.jpg"])
        self.assertNotIn("rating", found)  # it is Google's own, not a second opinion
        self.assertEqual(self.page(priceRange={"startPrice": {"units": "2000", "currencyCode": "TWD"}})["price_text"], "NT$2,000+")

    def test_a_place_that_takes_no_bookings_there_gets_facts_and_no_link(self):
        found = self.page(bookingLink=None, companyId=None, branchId=None)
        self.assertEqual((found["url"], found["price_text"]), (None, "NT$800–1,600"))
        self.assertEqual(inline.create_catalog().seats(found, "2027-01-12", 2, "19:00"), [])
        others = OtherSources({}, SearchQuery(area="台北", market="TW"), partners={"inline": SimpleNamespace(counterpart=lambda *_: found)})
        self.assertEqual(others.also_on({**ROW, "id": "ChIJsample000000000000000001"}, {}, "tw"), [])

    def test_another_place_or_none_is_no_page(self):
        self.assertIsNone(self.page(placeId="ChIJother0000000000000000001"))
        self.assertIsNone(inline.create_catalog().counterpart(PLACE, "TW"))

    def test_seats_of_the_day_for_the_party(self):
        day = {"result": [{"date": "2027-01-12", "status": "open", "times": {"18:00": [1, 2], "19:00": [2, 4], "20:00": [4]}}]}
        with patch.object(inline.client, "bookable_timeslots", return_value=day):
            self.assertEqual(inline.create_catalog().seats(self.page(), "2027-01-12", 2, "19:00"), ["18:00", "19:00"])

    def test_places_in_taiwan_carry_the_name_and_address_they_use_themselves(self):
        def find(words, near=None, *, lang, country):
            name, address = ("範例壽司", "臺北市範例路1號") if lang == "zh-TW" else ("Sample Sushi", "No. 1, Sample Rd")
            return [{"place_id": "ChIJsample000000000000000001", "name": name, "url": "https://maps.example/1", "rating": 4.2, "reviews": 9,
                     "address": address, "telephone": None, "lat": 25.0, "lng": 121.5, "kinds": ["Sushi restaurant"]}]
        row, = google_maps.GoogleMapsCatalog(find).search(SearchQuery(area="Taipei", genre="sushi", market="TW"))
        self.assertEqual((row["name"], row["address"], row["cuisine"]), ("範例壽司", "臺北市範例路1號", "Sushi"))
        self.assertTrue(row["word_listed"])


class GuestFactsTest(TestCase):
    def test_what_guests_paid_and_photographed_fills_only_a_gap(self):
        info = {"guest_price_text": "$50–60", "map_photo_urls": ["https://g.example/1"]}
        alone = completed(info, [])
        self.assertEqual((alone["price_text"], alone["hero_photo_urls"]), ("$50–60", ["https://g.example/1"]))
        page = {"proven": True, "price_text": "$50+", "photo_urls": [f"https://p.example/{n}" for n in range(5)]}
        both = completed(info, [page])
        self.assertEqual((both["price_text"], both["additional_photo_urls"]), ("$50+", page["photo_urls"]))
        few = completed(info, [{**page, "photo_urls": page["photo_urls"][:1]}])
        self.assertEqual(few["hero_photo_urls"], ["https://p.example/0", "https://g.example/1"])
        menus = completed({}, [{"proven": True, "menu_photos": ["https://inline.imgix.net/menus/m1.jpg"]}])
        self.assertEqual(menus["menu_photos"], ["https://inline.imgix.net/menus/m1.jpg"])
        self.assertEqual(completed({"menu_photos": ["https://own.example/menu.jpg"]}, [
            {"proven": True, "menu_photos": ["https://inline.imgix.net/menus/m1.jpg"]}])["menu_photos"],
            ["https://own.example/menu.jpg"])

    def test_hours_from_a_proven_page_fill_only_a_gap(self):
        page = {"proven": True, "provider": "yelp", "hours": "Mon 5:00 PM - 2:00 AM"}
        self.assertEqual(completed({}, [page])["hours"], page["hours"])
        self.assertEqual(completed({"hours": "Mon 17:00 - 23:00"}, [page])["hours"],
                         "Mon 17:00 - 23:00")
        self.assertNotIn("hours", completed({}, [{**page, "proven": False}]))

    def test_a_repeated_place_keeps_the_hours_either_page_listed(self):
        first = ({**ROW, "url": "https://opentable.example/1", "provider": "opentable"}, {})
        second = ({**ROW, "url": "https://www.yelp.com/biz/sample-grill", "provider": "yelp"},
                  {"hours": "Mon 5:00 PM - 2:00 AM"})
        kept = distinct([first, second])
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0][1]["hours"], "Mon 5:00 PM - 2:00 AM")

    def test_google_reads_them_from_the_page_of_the_place(self):
        venue = {"name": "Sample", "id": "ChIJx", "url": "u"}
        page = {"price_range": "$50–60", "photos": ["https://lh3.googleusercontent.com/a=w1200"]}
        info = google_maps.GoogleMapsCatalog(read=lambda *a, **k: page, reviews=lambda *a, **k: {}).enrich_shortlist(venue)
        self.assertEqual((info["guest_price_text"], info["map_photo_urls"]), ("$50–60", ["https://lh3.googleusercontent.com/a=w640-rj"]))
        def broken(*_, **__):
            raise ValueError("changed answer")
        info = google_maps.GoogleMapsCatalog(read=broken, reviews=broken).enrich_shortlist(venue)
        self.assertEqual((info["name"], info["guest_price_text"], info["map_photo_urls"]), ("Sample", None, []))


class Partner:
    def __init__(self, answer):
        self.answer, self.asked = answer, 0

    def counterpart(self, place, market, locale):
        self.asked += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class PartnerPagesTest(TestCase):
    def test_preview_is_only_for_initial_undated_us_cards(self):
        from tabetai.application.recommendation.plan import is_preview
        args = SimpleNamespace(market="US", date=None)
        self.assertTrue(is_preview(args, None))
        self.assertFalse(is_preview(args, ["selected"]))
        for change in ({"market": "TW"}, {"date": "2030-01-01"}, {"next_batch": True}):
            self.assertFalse(is_preview(SimpleNamespace(**{**vars(args), **change}), None))

    def test_preview_keeps_list_evidence_and_defers_unlinked_queries(self):
        partner = Partner({**PLACE, "url": "https://partner.example/detail"})
        listing = {**PLACE, "url": "https://partner.example/list"}
        source = SimpleNamespace(listing=lambda q: [listing])
        others = OtherSources({"opentable": source}, SearchQuery(market="US"), partners={"opentable": partner})
        others.arrived(1)
        rows = others.matches(ROW, {}, "tw", preview=True)
        self.assertEqual([r["url"] for r in rows], [listing["url"]])
        self.assertEqual(partner.asked, 0)
        self.assertFalse(rows[0].get("proven"))
        self.assertTrue(others.matches(ROW, {}, "tw")[0]["proven"])
        self.assertEqual(partner.asked, 1)

    def test_direct_link_and_list_work_overlap_without_losing_later_partners(self):
        from threading import Event
        started, finish, calls = Event(), Event(), []
        def seller(*args):
            calls.append(1)
            started.set()
            return {**PLACE, "url": "https://resy.com/cities/ny/venues/sample"} if finish.wait(2) else None
        other = Partner(None)
        sources = OtherSources({"local": SimpleNamespace(listing=lambda q: [dict(ROW, provider="local")])}, SearchQuery(market="US"),
                               partners={"resy": SimpleNamespace(counterpart=seller), "yelp": other})
        sources.arrived(1)
        row = dict(ROW, resy_url="https://resy.com/cities/ny/venues/sample")
        def match(*args, **kwargs):
            self.assertTrue(started.wait(2))
            finish.set()
            return None
        with patch("tabetai.application.integration.combined.confirmed_match", side_effect=match):
            self.assertEqual(sources.matches(row, {}, "tw", preview=True)[0]["provider"], "resy")
        self.assertEqual(other.asked, 0)
        sources.matches(row, {}, "tw")
        self.assertEqual(other.asked, 1)
        self.assertEqual(len(calls), 1)

    def test_a_page_is_read_once_and_a_refusal_leaves_the_others(self):
        good = Partner({"url": "https://ot.example/1", "name": "Sample", "rating": 4.7, "photo_urls": ["https://p.example/1"]})
        shut = Partner(status_error("", 403, "no", None))
        sources = OtherSources({}, SearchQuery(area="New York", market="US"), partners={"opentable": good, "yelp": shut})
        for _ in range(2):
            pages = sources.matches(ROW, {}, "tw")
            self.assertEqual([(p["provider"], p["proven"]) for p in pages], [("opentable", True)])
        self.assertEqual((good.asked, shut.asked), (1, 1))
        self.assertEqual(sources.report()["yelp"], "refused")

    def test_a_card_takes_only_what_it_lacks_and_only_from_proven_pages(self):
        page = {"proven": True, "price_text": "$50+", "telephone": "2", "photo_urls": ["https://p.example/1"]}
        info = completed({"telephone": "1"}, [page])
        self.assertEqual((info["telephone"], info["price_text"], info["additional_photo_urls"]), ("1", "$50+", ["https://p.example/1"]))
        own = {"additional_photo_urls": ["https://own.example/1"]}
        self.assertEqual(completed(own, [page])["additional_photo_urls"], ["https://own.example/1", "https://p.example/1"])
        full = {"hero_photo_urls": [f"https://own.example/{n}" for n in range(5)]}
        self.assertNotIn("additional_photo_urls", completed(full, [page]))
        self.assertEqual(completed({}, [{**page, "proven": False}]), {})


    def test_seats_come_from_the_first_partner_that_sells_one(self):
        def seller(answer):
            def seats(page, day, people, clock):
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return SimpleNamespace(seats=seats)
        pages = [{"provider": name, "proven": True} for name in ("opentable", "yelp", "resy")]
        days = [{"date": "2027-01-12", "times": [], "status": "unknown", "reason": "slots_not_listed"}]
        query = SearchQuery(area="New York", market="US")
        def found(first, last):
            partners = {"opentable": seller(first), "yelp": Partner(None), "resy": seller(last)}
            return OtherSources({}, query, partners=partners).partner_days(pages, days, 2, "19:00")[0]
        self.assertEqual((found(["12:00", "19:00"], ["20:00"])["times"]), ["19:00"])
        late = found(status_error("", 403, "no", None), ["20:00"])
        self.assertEqual((late["times"], late["provider"], late["status"]), (["20:00"], "resy", "available"))
        self.assertEqual(found([], []), days[0])


class InlinePhotoTest(TestCase):
    def test_a_card_leads_with_the_smaller_copy_of_a_photo(self):
        page = {"photos": ["https://inline.imgix.net/a.jpg", "https://inline.imgix.net/b.jpg"]}
        with patch.object(inline.InlineCatalog, "enrich", return_value=page):
            info = inline.InlineCatalog().enrich_shortlist({"url": "https://inline.app/booking/a/b"})
        self.assertEqual(info["hero_photo_url"], "https://inline.imgix.net/a.jpg?w=640")


class RepeatedPlaceTest(TestCase):
    def test_a_place_and_the_booking_page_it_names_are_one_restaurant(self):
        page = {"provider": "opentable", "url": "https://p.example/1", "name": "Sample Chop House - Downtown"}
        place = {"provider": "google_maps", "url": "https://g.example/1", "name": "Sample Chop House Steakhouse Downtown NYC"}

        def names(*rows):
            return [row["url"] for row, _ in distinct([(row, {}) for row in rows], prefer=lambda r: r["provider"] == "google_maps")]
        self.assertEqual(len(names(page, place)), 2)
        for link in ({"opentable_url": page["url"]}, {"proven_urls": [page["url"]]}):
            self.assertEqual(names(page, {**place, **link}), [place["url"]])
        far = {"geo": {"lat": 40.7, "lng": -74.0}}, {"geo": {"lat": 40.8, "lng": -74.0}}
        self.assertEqual(len(names({**page, **far[0]}, {**place, **far[1], "opentable_url": page["url"]})), 2)


class OwnSeatsTest(TestCase):
    def test_a_row_of_a_listed_platform_gets_the_seats_of_its_own_page(self):
        asked = []
        shop = SimpleNamespace(listing=lambda _: [], seats=lambda page, *rest: asked.append((page["url"], *rest)) or ["19:00"])
        others = OtherSources({"opentable": shop}, SearchQuery(area="銀座"))
        day, = others.partner_days([{"provider": "opentable", "url": "https://p.example/1", "proven": True}],
                                   [{"date": "2027-01-12", "times": []}], 2, "19:00")
        self.assertEqual((day["times"], day["provider"]), (["19:00"], "opentable"))
        self.assertEqual(asked, [("https://p.example/1", "2027-01-12", 2, "19:00")])

    def test_a_listed_or_main_platform_that_proved_the_place_is_asked_for_a_table(self):
        shop = SimpleNamespace(listing=lambda _: [], seats=lambda *_: ["19:00"])
        days = [{"date": "2027-01-12", "times": []}]
        for others in (OtherSources({"opentable": shop}, SearchQuery(area="London", market="GB")),
                       OtherSources({}, SearchQuery(area="서울", market="KR"), primary="naver", primary_catalog=shop)):
            name = "naver" if others._primary_lookup else "opentable"
            page = {"provider": name, "url": "https://p.example/1"}
            self.assertEqual(others.partner_days([{**page, "same_place": True}], days, 2, "19:00")[0]["times"], ["19:00"])
            self.assertEqual(others.partner_days([page], days, 2, "19:00")[0]["times"], [])  # nobody proved this page

    def test_a_day_says_that_no_platform_takes_this_party(self):
        class Shop:
            def __init__(self, why):
                self.why = why
            def seats(self, *asked):
                return self.seats_answer(*asked)[0]
            def seats_answer(self, *_):
                return [], self.why
        for other, reason in (("no_online_booking", "party_too_small"), (None, "x"), ("sold_out", "x")):
            others = OtherSources({}, SearchQuery(area="서울", market="KR"), partners={"naver": Shop("party_too_small"), "catchtable": Shop(other)})
            pages = [{"provider": name, "url": f"https://{name}.example/1", "proven": True} for name in ("naver", "catchtable")]
            day, = others.partner_days(pages, [{"date": "2027-01-12", "reason": "x"}], 2, "19:00")
            self.assertEqual(day["reason"], reason, other)

    def test_times_seen_before_the_choice_stay_when_the_partner_page_is_late(self):
        from tabetai.application.recommendation.preparation import _Reads
        asked = []
        later = SimpleNamespace(calendar=lambda *_: {}, limits_of=lambda *_: {}, partner_days=lambda pages, days, people, clock: asked.extend(p["url"] for p in pages) or days,
                                ready_matches=lambda url: [{"url": "https://p.example/2"}])
        args = SimpleNamespace(limit=5, date="2027-01-12", time="19:00", people=2)
        run = SimpleNamespace(args=args, others=later, catalog=None,
                              availability=lambda r, *_, **__: [{"date": "2027-01-12", "times": r["available_times"], "status": "available", "reason": None}])
        made = _Reads.__new__(_Reads)
        made.run, made.confirmed_days = run, lambda r: None
        row = {"url": "https://g.example/1", "available_times": ["19:00"], "seats_found": True, "seats_from": "resy"}
        day, = made._days(1, row, {}, [])
        self.assertEqual((day["times"], day["provider"], day["status"]), (["19:00"], "resy", "available"))
        self.assertEqual(asked, ["https://g.example/1", "https://p.example/2"])  # with a page that matched late

    def test_the_week_comes_from_the_platform_that_was_read(self):
        from tabetai.application.recommendation.preparation import _Reads
        week = {"day_states": {"2027-01-12": "open", "2027-01-13": "open"}, "day_offers": {"2027-01-13": 30}}
        args = SimpleNamespace(date="2027-01-12", people=2)
        shop = SimpleNamespace(calendar=lambda page, day, people: week if page["url"].startswith("https://p.") else {})
        others = OtherSources({}, SearchQuery(area="Paris", market="FR"), partners={"thefork": shop})
        pages = [{"provider": "thefork", "url": "https://p.example/1"}]
        for catalog, url, proven, seller in ((shop, "https://p.example/1", False, "own"), (None, "https://g.example/1", True, "thefork"),
                                             (shop, "https://g.example/1", True, "thefork"), (None, "https://g.example/1", False, None)):
            made, row = _Reads.__new__(_Reads), {"url": url, "provider": "own", "day_states": {"2027-01-13": "full"}}
            made.run = SimpleNamespace(args=args, others=others, catalog=catalog)
            made._calendar(row, [{**pages[0], "proven": proven}])
            self.assertEqual((row.get("seat_offers") or {}).get("provider"), seller)
            self.assertEqual(row["day_states"], {"2027-01-12": "open", "2027-01-13": "full"} if seller else {"2027-01-13": "full"})

    def test_seats_found_before_the_choice_are_not_asked_for_again(self):
        asked = []
        partner = SimpleNamespace(
            counterpart=lambda place, *_: asked.append("page") or {"url": "https://p.example/1", "name": place["name"]},
            seats=lambda *_: asked.append("seats") or ["12:00", "19:00"])
        others = OtherSources({}, SearchQuery(area="台北", market="TW"), partners={"inline": partner})
        row, info = {"provider": "google_maps", "id": "1", "url": "https://g.example/1", "name": "甲"}, {"name": "甲"}
        self.assertEqual(others.seat_times(row, info, "tw", "2027-01-12", 2, "19:00"), ["19:00"])
        pages = others.matches(row, info, "tw")
        day, = others.partner_days(pages, [{"date": "2027-01-12"}], 2, "19:00")
        self.assertEqual((day["times"], day["provider"], asked), (["19:00"], "inline", ["page", "seats"]))


class GoogleBookingTest(TestCase):
    def test_a_place_carries_its_booking_pages(self):
        place = {"name": "Sample Grill", "place_id": "x", "url": "u", "rating": 4, "reviews": 1, "address": None, "telephone": None,
                 "lat": 1, "lng": 2, "site": "https://grill.example/",
                 "booking": ["https://www.sevenrooms.com/reservations/s", "https://www.resy.com/cities/ny/sample?rwg_token=1",
                             "https://www.opentable.com/restaurant/profile/1001?ref=1068"]}
        row = google_maps._row(place)
        self.assertEqual((row["resy_url"], row["opentable_url"], row["official_url"]),
                         ("https://resy.com/cities/ny/venues/sample", "https://www.opentable.com/restaurant/profile/1001", place["site"]))
        self.assertNotIn("resy_url", google_maps._row({**place, "booking": []}))


class AnyWordTest(TestCase):
    def test_a_word_that_is_no_cuisine_is_searched_abroad_and_refused_in_japan(self):
        seen = []

        class Catalog:
            area_scope = staticmethod(lambda area: area)

            def search_page(self, query):
                seen.append(query.dish)
                return [], False

        plan = SimpleNamespace(menu_required=False, shortlist=5, output_count=5, page_limit=1)
        args = SimpleNamespace(muse_once=True, regional_alternatives=True, limit=5)
        with patch("tabetai.application.search.regional.discover_pages",
                   side_effect=lambda catalog, query, *_, **__: (catalog.search_page(query)[0], [])), \
             patch("tabetai.application.search.regional.replace", side_effect=lambda value, **_: value):
            for market, found in (("US", True), ("JP", False)):
                query = SearchQuery(area="New York", dish=("brunch",), market=market)
                intent = discover_with_region(Catalog(), query, plan, lambda rows: rows, 0, args, "any")[2]
                self.assertEqual(intent is not None, found, market)
        self.assertEqual(seen, [("brunch",)] * 2)
