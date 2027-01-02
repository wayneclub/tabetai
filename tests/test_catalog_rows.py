"""Every platform's rows use the same names, so the ranking and the cards can read them."""
from unittest import TestCase

from tabetai.domain.discovery_rank import reputation
from tabetai.domain.google_place import feature_id, place_id, place_link
from tabetai.domain.signals.policies import _payment_info
from tabetai.ports.catalog import Row, SearchQuery
from tabetai.providers import registry
from tabetai.providers.adapters import catchtable, chope, eatigo, google_maps, grab_dineout, hotpepper, hungry_hub, ifoodie, ikyu, inline, kakao, naver, openrice, opentable, resy, tablecheck, tabelog, thefork, tripadvisor, wongnai, yelp

BUSINESS = {"encid": "x" * 22, "alias": "sample", "name": "Sample", "rating": 4.5, "reviewCount": 900,
            "phoneNumber": {"formatted": "+1 212-555-0100"},
            "location": {"geoCoordinate": {"latitude": 40.7, "longitude": -73.9}}}
PLACE = {"place_id": "ChIJsample", "name": "Sample", "url": "https://www.google.com/maps/place/?q=place_id:ChIJsample",
         "rating": 4.6, "reviews": 109, "address": "1 Sample Ave", "telephone": "+1 212-555-0100",
         "lat": 40.7, "lng": -73.9, "feature": "0x1:0x2"}
GINZA = {**PLACE, "lat": 35.67, "lng": 139.76}


def samples():
    yield "tabelog", tabelog.parse_list(
        '<div class="list-rst js-bookmark js-rst-cassette-wrap" data-detail-url="https://tabelog.com/tokyo/A1301/A130101/13000001/">'
        '<a class="cpy-rst-name">Sample</a><span class="c-rating__val list-rst__rating-val">3.58</span>'
        '<em class="cpy-review-count">1,234</em></div>')
    yield "tablecheck", [tablecheck._normalize_search_v4_hit(
        {"slug": "sample", "names": {"ja": "店"}, "location": {"lat": 35.6, "lng": 139.7}}, locale="tw", checked_at="2027-01-01T00:00:00Z")]
    yield "ikyu", [ikyu._normalize_restaurant_edge(
        {"node": {"restaurantId": "100001", "name": "店", "rating": {"totalCount": 41, "totalValue": 4.7}, "phoneNumber": "03-0000-0000"}},
        SearchQuery(), "2027-01-01T00:00:00Z")]
    yield "hotpepper", hotpepper.parse_web_search(
        '<div class="shopDetailTop" data-lat="35.6" data-lon="139.7"><p class="parentGenreName">居酒屋｜上野</p>'
        '<h3 class="shopDetailStoreName"><a href="/strJ000000001/">店名</a></h3></div>')
    yield "opentable", opentable._parse_multi_search_restaurants({"data": {"restaurantSearchV2": {"searchResults": {"restaurants": [
        {"restaurantId": 53258, "name": "店", "coordinates": {"latitude": 35.6, "longitude": 139.7},
         "address": {"line1": "1 Sample St", "city": "Chuo"},
         "statistics": {"reviews": {"allTimeTextReviewCount": 12, "ratings": {"overall": {"rating": 4.6}}}}}]}}}})
    yield "yelp", [yelp._normalize_business(BUSINESS), yelp._normalize_business(
        BUSINESS, review_data={"reviews": [{"rating": 5, "text": {"full": "Good"}}]})]
    yield "resy", [resy._normalize_venue({
        "id": {"resy": 1}, "name": "Sample", "url_slug": "sample", "contact": {"phone_number": "+12125550100"},
        "rater": [{"name": "Resy", "score": 4.8, "total": 212}],
        "location": {"url_slug": "new-york-ny", "geo": {"lat": 40.7, "lon": -73.9}}})]
    yield "google_maps", google_maps.GoogleMapsCatalog(lambda *a, **k: [GINZA]).search(SearchQuery(area="銀座"))
    yield "inline", [inline._normalize_venue({
        "name": "Sample", "branchId": "-SampleBranchId", "placeId": "ChIJsample",
        "bookingLink": "https://inline.app/booking/-SampleCompanyId%3Ainline-live-2/-SampleBranchId",
        "rating": 4.6, "ratingCount": 120, "address": "1 Sample Rd", "phoneNumber": "02 1234 5678",
        "location": {"latitude": 25.04, "longitude": 121.54},
    })]
    yield "tripadvisor", [tripadvisor._normalize_list_row({
        "locationId": 100001, "name": "Sample",
        "detailPageRoute": {"url": "/Restaurant_Review-g1-d100001-Reviews-Sample.html"},
        "location": {"geoPoint": {"latitude": 35.6, "longitude": 139.7}},
        "reviewRatingAndCount": {"responseData": {"count": 88, "rating": 4.4}},
        "taLocation": {"contact": {"telephone": "+81 3-0000-0000",
                                   "streetAddress": {"fullAddress": "1 Sample St"}}},
        "reviewSnippetsV2": {"reviews": [{"text": "Good"}]},
    })]
    yield "ifoodie", [ifoodie._normalize_row({
        "id": "aaaaaaaaaaaaaaaaaaaaaaaa", "name": "Sample",
        "ifoodie_rating": 4.4, "visit_cnt": 88, "avg_price": 220,
        "address": "1 Sample Rd", "phone": "02-0000-0000",
        "lat": 25.03, "lng": 121.54,
        "cover_url": "https://lh3.googleusercontent.com/sample=s600",
        "categories": ["牛肉麵"],
    })]
    yield "naver", [naver._normalize_row({
        "id": "1000000001", "name": "Sample",
        "visitorReviewScore": "4.8", "visitorReviewCount": "88",
        "address": "1 Sample Rd", "virtualPhone": "02-0000-0000",
        "x": "127.05", "y": "37.54",
        "imageUrl": "https://ldb-phinf.pstatic.net/sample.jpg",
        "category": "라면",
        "visitorReviews": [{"review": "Good", "reviewId": "r1"}],
    })]
    yield "kakao", [kakao._normalize_list_row({
        "id": "1000000001", "name": "Sample Ramen", "rating": 4.6, "reviews": 88,
        "address": "1 Sample Rd", "category": "라멘",
        "photo_url": "https://t1.kakaocdn.net/local/kakaomapPhoto/review/sample.jpg",
    })]
    yield "catchtable", [catchtable._normalize_search_row({
        "shopRef": "SampleShopRef0001", "alias": "sample_ramen", "shopName": "Sample Ramen",
        "foodKind": "Ramen", "landName": "Seongsu", "address": "1 Sample-ro, Seongdong-gu, Seoul",
        "latitude": 37.54, "longitude": 127.05,
        "previewImage": "https://ugc-images.catchtable.co.kr/shop/manager/images/sample.jpg",
        "review": {"totalCount": 88, "totalScoreAvg": 4.6},
    })]
    yield "wongnai", [wongnai._normalize_row({
        "publicId": "100001Aa", "name": "Sample Sushi", "displayName": "Sample Sushi",
        "lat": 13.73, "lng": 100.56, "rating": 4.4,
        "priceRange": {"name": "THB 301-500"},
        "categories": [{"internationalName": "Sushi"}],
        "defaultPhoto": {"contentUrl": "https://img.wongnai.com/p/sample.jpg"},
        "statistic": {"rating": 4.4, "numberOfReviews": 88},
        "contact": {"address": {"street": "1 Sample Soi", "city": {"name": "Bangkok"}},
                    "phoneno": "02-000-0000"},
    })]
    yield "openrice", [openrice._normalize_row({
        "poiId": 100001, "name": "Sample Sushi", "nameUI": "Sample Sushi",
        "urlUI": "/en/hongkong/r-sample-sushi-r100001",
        "address": "1 Sample Street", "scoreOverall": 4.6, "reviewCount": 88,
        "priceUI": "$201-400", "mapLatitude": 22.28, "mapLongitude": 114.18,
        "phones": ["2000 0000"], "categories": [{"name": "Sushi"}],
        "doorPhoto": {"url": "https://static6.orstatic.com/userphoto2/photo/sample.jpg"},
    })]
    yield "eatigo", [eatigo._normalize_row({
        "bid": 3371000000001, "name": "Sample Buffet",
        "cover_image": "/imgs/branch/cover/sample_a.jpg",
        "ratings": "4.5", "review_count": 88, "avg_price_range": 2,
        "lat": 1.29, "lng": 103.85, "area": "Singapore",
        "cuisine_tags": [{"id": 12470, "name": "Buffet"}],
    })]
    yield "hungry_hub", [hungry_hub._normalize_row({
        "id": "1001", "attributes": {
            "name": "Sample Buffet", "slug": "sample-buffet-bangkok",
            "reviews_score": 4.8, "reviews_count": 88,
            "price_and_pricing_type": {"amount": 659, "format": "฿659"},
            "lat": "13.74", "lng": "100.54", "location": "Gaysorn",
            "cuisine": "International", "address": "1 Sample Rd", "phone": "020001111",
            "image_cover_url": {"large": "/uploads/restaurants/1001/cover.jpg"},
        },
    })]
    yield "chope", [chope._normalize_card({
        "slug": "sample-sushi-sg", "rid": "samplesushisg123",
        "name": "Sample Sushi", "location": "Orchard",
        "photo_url": "https://static.chope.co/uploads/2024/10/sample.jpg",
        "rating": 4.7, "reviews": 88, "price_range": "$$$",
        "menu_available": True, "deal_available": False,
        "vendor_type": "reservable", "city": "singapore",
    })]
    yield "grab_dineout", [grab_dineout._normalize_row({
        "id": "4-SAMPLEID0001", "name": "Sample Bistro",
        "cuisine": "Japanese, Sushi", "rating": 4.7, "voteCount": 88,
        "priceTag": "$$",
        "imageUrl": "https://huawei-food-cms.grab.com/compressed_webp/merchants/4-SAMPLEID0001/dineinhero/sample.webp",
        "_url": "https://dineout.grab.com/sg/en/restaurants/sample-bistro-singapore--4-SAMPLEID0001",
    }, area="Orchard", market="SG")]
    yield "thefork", [thefork.normalize_seo_row({
        "id": "e698b8e6-1bff-4ac2-8913-e4cb969a2fa7",
        "legacyId": 4712,
        "name": "Le Train Bleu",
        "slug": "le-train-bleu",
        "servesCuisine": "French",
        "aggregateRatings": {"thefork": {"ratingValue": 8.9, "reviewCount": 12851}},
        "avgPrice": {"value": 8700, "currency": {"isoCurrency": "EUR", "decimalPosition": 2}},
        "attributes": {"formattedShortAddress": "75012 Paris", "deals": [], "distinctions": []},
        "mainPhotoUrl": "https://cdn.thefork.com/tf-lab/image/upload/restaurant/sample/cover.jpg",
    })]
    import json
    from pathlib import Path
    from tabetai.providers.clients import eatapp as eatapp_client
    from tabetai.providers.clients import reztoran as reztoran_client
    from tabetai.providers.clients import zomato as zomato_client
    yield "reztoran", reztoran_client.parse_directory(
        (Path(__file__).parent / "fixtures" / "reztoran" / "directory.html").read_text(encoding="utf-8")
    )[:1]
    yield "eatapp", eatapp_client.parse_directory_html(
        (Path(__file__).parent / "fixtures" / "eatapp" / "directory_dubai.html").read_text(encoding="utf-8")
    )[0][:1]
    yield "zomato", zomato_client.parse_search_response(
        json.loads((Path(__file__).parent / "fixtures" / "zomato" / "search_dubai.json").read_text(encoding="utf-8"))
    )[0][:1]


class CatalogRowTest(TestCase):
    # OMAKASE's cards are read by a pattern of the whole page. Its rows have no rating, place or contact.
    NOT_SAMPLED = {"omakase"}

    def test_every_searchable_platform_is_here(self):
        self.assertEqual({name for name, _ in samples()} | self.NOT_SAMPLED, set(registry.names("search")))

    def test_the_rows_use_the_shared_names_and_types(self):
        kinds = {"rating": (int, float), "reviews": int, "address": str, "telephone": str, "reviews_recent": list}
        self.assertLess(set(kinds), set(Row.__annotations__))
        for platform, rows in samples():
            self.assertTrue(rows, platform)
            for row in rows:
                with self.subTest(platform=platform):
                    self.assertEqual(row.get("provider") or "tabelog", platform)
                    self.assertTrue(row["name"])
                    self.assertTrue(row["url"].startswith("https://"))
                    for key, kind in kinds.items():
                        self.assertIsInstance(row.get(key), (kind, type(None)) if not isinstance(kind, tuple) else (*kind, type(None)), key)
                    if row.get("geo") is not None:
                        self.assertEqual(set(row["geo"]), {"lat", "lng"})
                    for other in ("review_count", "phone", "lat", "latitude"):
                        self.assertNotIn(other, row)
                    for review in row.get("reviews_recent") or ():
                        self.assertLessEqual({"rating", "excerpt"}, set(review))

    def test_the_ranking_reads_ratings_and_counts_of_each(self):
        counts = {"tabelog": 1234, "ikyu": 41, "yelp": 900, "google_maps": 109, "resy": 212, "inline": 120, "opentable": 12, "tripadvisor": 88, "ifoodie": 88, "naver": 88, "kakao": 88, "catchtable": 88, "wongnai": 88, "openrice": 88, "eatigo": 88, "hungry_hub": 88, "chope": 88, "grab_dineout": 88, "thefork": 12851, "reztoran": 4824, "zomato": 105}
        for platform, rows in samples():
            reputation(rows, platform)
            for row in rows:
                self.assertEqual(row["reputation"]["reviews"], counts.get(platform), platform)


class GoogleListTest(TestCase):
    def found(self, query, *answers):
        asked, answers = [], list(answers)
        def find(words, near=None, **spoken):
            asked.append((words, near, spoken))
            return answers.pop(0)
        return google_maps.GoogleMapsCatalog(find).search(query), asked

    def test_a_place_abroad_is_found_first_and_searched_around(self):
        rows, asked = self.found(SearchQuery(area="New York", genre="sushi", market="US"), [{**PLACE, "lat": 40.0, "lng": -74.0}], [PLACE])
        spoken = {"lang": "en", "country": "us"}
        self.assertEqual(asked, [("New York", None, spoken), ("sushi", {"lat": 40.0, "lng": -74.0}, spoken)])
        self.assertEqual(rows[0]["reviews"], 109)

    def test_a_japanese_area_needs_no_request_for_its_position(self):
        _, asked = self.found(SearchQuery(area="銀座", genre="sushi"), [GINZA])
        self.assertEqual(len(asked), 1)
        self.assertEqual(asked[0][0], "寿司")
        self.assertEqual(asked[0][2], {"lang": "ja", "country": "jp"})

    def test_an_area_nobody_knows_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "does not know"):
            self.found(SearchQuery(area="Nowhere", market="US"), [])

    def test_a_cuisine_counts_as_listed_only_when_the_first_labels_say_it(self):
        kinds = [["Sushi restaurant", "Japanese restaurant"], ["Poke bar", "Caterer", "Salad shop", "Sushi restaurant"]]
        rows, _ = self.found(SearchQuery(area="銀座", genre="sushi"), [{**GINZA, "kinds": k} for k in kinds])
        self.assertEqual([bool(r.get("word_listed")) for r in rows], [False, False])  # Japanese words, English labels
        rows, _ = self.found(SearchQuery(area="New York", genre="sushi", market="US"), [PLACE], [{**PLACE, "kinds": k} for k in kinds])
        self.assertEqual([bool(r.get("word_listed")) for r in rows], [True, False])
        self.assertEqual(rows[0]["area_genre"], "New York / Sushi, Japanese")

    def test_the_shortlist_brings_what_guests_wrote(self):
        def reviews(feature, **asked):
            self.assertEqual((feature, asked["lang"]), ("0x89c25921cef8e9f7:0xaa99e5a67275f635", "zh-TW"))
            return {"items": [{"rating": 5, "text": "好吃", "published_at": "2026-12-01T00:00:00Z"}, {"rating": 1}]}
        row = google_maps._row({**PLACE, "place_id": place_id("0x89c25921cef8e9f7:0xaa99e5a67275f635")})
        self.assertEqual(google_maps.GoogleMapsCatalog(read=lambda *_, **__: None, reviews=reviews).enrich_shortlist(row, "tw")["reviews_recent"],
                         [{"rating": 5, "excerpt": "好吃", "date": "2026-12-01"}])

        spoken = []
        catalog = google_maps.GoogleMapsCatalog(read=lambda *_, **__: None, reviews=lambda feature, **asked: spoken.append(asked["lang"]) or {})
        catalog.speak("en")
        catalog.enrich_shortlist(row, "tw")
        self.assertEqual(spoken, ["en"])  # the guest's language, not the list's default one

        def broken(*_, **__):
            raise ValueError("changed answer")
        self.assertEqual(google_maps.GoogleMapsCatalog(read=lambda *_, **__: None, reviews=broken).enrich_shortlist(row, "tw")["reviews_recent"], [])

    def test_ramen_abroad_is_not_presumed_to_be_cash_only(self):
        self.assertEqual(_payment_info({}, "ramen")["cash_warning"], "maybe_cash_only")
        self.assertIsNone(_payment_info(google_maps._row(PLACE), "ramen")["cash_warning"])
        self.assertIsNone(_payment_info({}, "ramen", None, "US")["cash_warning"])

    def test_a_guest_reads_pages_in_a_language_they_know(self):
        from tabetai.ports.catalog import page_locale
        self.assertEqual([page_locale(*x) for x in (("ko", "KR"), ("ko", "JP"), ("zh-TW", "KR"), (None, "KR"), ("en", "JP"), ("en", "TW"),
                                                  ("zh-TW", "US"), ("zh-CN", "GB"), ("en", "US"), ("ja", "GB"), ("ko", "US"))],
                         ["kr"] + ["tw"] * 7 + ["en"] * 3)

    def test_taiwan_dollars_read_as_people_write_them(self):
        from tabetai.presentation.muse.common import foreign_price
        self.assertEqual([foreign_price(x) for x in ("TWD 3000", "TWD 800-1400", "$$ - $$$", None)],
                         ["NT$3,000", "NT$800–1,400", "$$ - $$$", None])

    def test_a_resy_page_loses_its_old_date(self):
        site = "https://resy.com/cities/new-york-ny/venues/sample?date=2024-05-23&seats=2"
        rows, _ = self.found(SearchQuery(area="銀座"), [{**GINZA, "site": site}])
        self.assertEqual(rows[0]["official_url"], "https://resy.com/cities/new-york-ny/venues/sample")

    def test_a_card_link_leads_back_to_its_place(self):
        pid = place_id("0x89c25921cef8e9f7:0xaa99e5a67275f635")
        url, asked = place_link("Sample", pid), []
        def read(wanted, **spoken):
            asked.append((wanted, spoken["lang"]))
            return {**PLACE, "place_id": wanted, "time_zone": "America/New_York"}
        self.assertEqual(registry.resolve(url=url).name, "google_maps")
        self.assertEqual(google_maps.GoogleMapsCatalog(read=read).detail(url)["telephone"], PLACE["telephone"])
        self.assertEqual(asked, [(pid, "en")])
        # A different returned branch must not provide the selected place's
        # phone, histogram or any other venue-specific facts.
        with self.assertRaisesRegex(ValueError, "gave no facts"):
            google_maps.GoogleMapsCatalog(read=lambda *_a, **_k: PLACE).detail(url)
        self.assertEqual(feature_id(pid), "0x89c25921cef8e9f7:0xaa99e5a67275f635")
        self.assertIsNone(feature_id("ChIJbroken"))

    def test_the_rating_floor_keeps_unrated_places(self):
        rows, _ = self.found(SearchQuery(area="銀座", min_rating=4.0), [{**GINZA, "rating": 3.1}, {**GINZA, "rating": None}])
        self.assertEqual([r["rating"] for r in rows], [None])

    def test_sort_by_rating_and_reviews(self):
        places = [
            {**GINZA, "name": "A", "rating": 4.2, "reviews": 500},
            {**GINZA, "name": "B", "rating": 4.9, "reviews": 40},
            {**GINZA, "name": "C", "rating": 4.6, "reviews": 200},
        ]
        by_rating, _ = self.found(SearchQuery(area="銀座", sort="rating"), places)
        self.assertEqual([r["name"] for r in by_rating], ["B", "C", "A"])
        by_reviews, _ = self.found(SearchQuery(area="銀座", sort="reviews"), places)
        self.assertEqual([r["name"] for r in by_reviews], ["A", "C", "B"])
