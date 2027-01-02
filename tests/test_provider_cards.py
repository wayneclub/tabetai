"""Every registered platform goes through the same card and branch checks."""
from argparse import Namespace
import base64
import re
from io import BytesIO
from PIL import Image
from unittest import TestCase

from tabetai.domain.platforms import MAP_SOURCE, PLATFORMS
from tabetai.domain.values import venue_address
from tabetai.presentation.muse.assets import platform_icon_data_uri, platform_logo_html
from tabetai.presentation.muse.ratings import ratings
from tabetai.presentation.muse.recommendation import _render_card
from tabetai.providers.profiles import PROFILES


class ProviderCardsTest(TestCase):
    def test_every_platform_has_a_square_offline_badge(self):
        self.assertEqual({p.name for p in PROFILES}, set(PLATFORMS))
        for provider in PLATFORMS:
            with self.subTest(provider=provider):
                uri = platform_icon_data_uri(provider)
                self.assertTrue(uri)
                for size in (16, 24):
                    badge = platform_logo_html(provider, size=size)
                    self.assertIn("background-origin:border-box;border:0", badge)
                    self.assertIn("background-size:cover", badge)
                data = base64.b64decode(uri.split(",", 1)[1], validate=True)
                with Image.open(BytesIO(data)) as badge_image:
                    self.assertEqual(badge_image.format, "WEBP")
                    width, height = badge_image.size
                self.assertEqual(width, height)
                self.assertGreaterEqual(width, 96)

    def test_branch_sources_keep_their_own_rating_count_and_logo(self):
        args = Namespace(lang="en", date=None, time=None, budget=None, people=None, market="SG")
        google = {"rating": 4.7, "reviews": 321, "address": "Map address"}
        for provider in PLATFORMS:
            with self.subTest(provider=provider):
                row = dict(provider=provider, name="Shop", market="SG", url="https://shop.example/",
                           source_rating=4.2, source_reviews=123)
                info = {"google": google, "address": "서울 1-2", "address_display": "Seoul 1-2"}
                card = _render_card(1, row, info, None, args, "")
                self.assertIn(platform_icon_data_uri(provider), card)
                self.assertIn(platform_icon_data_uri(MAP_SOURCE), card)
                self.assertIn('data-copy="서울 1-2"', card)
                self.assertIn('>Seoul 1-2</span>', card)
                self.assertNotIn('data-copy="Seoul', card)
                sources = ratings(row, google=google)
                self.assertEqual(len(sources), 1 if provider == MAP_SOURCE else 2)
                if provider != MAP_SOURCE:
                    self.assertEqual([(r.value, r.reviews) for r in sources], [(4.2, 123), (4.7, 321)])
                    self.assertEqual(len(ratings(row)), 1)

    def test_only_fill_missing_address_from_matched_place(self):
        info = {"google": {"address": "Map"}}
        self.assertEqual(venue_address({}, info), "Map")
        self.assertEqual(venue_address({"address": "List"}, info), "List")
        self.assertIsNone(venue_address({}, {}))

    def test_address_reading_preserves_branch_numbers(self):
        from tabetai.localization.translate import address_gloss
        source = "서울 33길 18 1층 101호"
        translated = "首爾 33街 18號 1樓 101室"
        self.assertEqual(address_gloss(source, translated), translated)
        for wrong in ("新沙洞 589-1", translated.replace("101", "102"), source):
            self.assertIsNone(address_gloss(source, wrong))

    def test_deferred_listing_waits_for_identity(self):
        from tabetai.application.integration.google_facts import GoogleFacts
        from unittest.mock import Mock
        facts = Mock(_places={})
        row = {"url": "https://shop.example/", "name": "Shop"}
        GoogleFacts.start(facts, row, {"_detail_deferred": True})
        facts._submit.assert_not_called()
        GoogleFacts.start(facts, row, {"_detail_deferred": True, "_identity_ready": True, "address": "1 Road"})
        facts._submit.assert_called_once()

    def test_hero_derivatives_and_size_duplicates(self):
        from tabetai.domain.values import card_photos
        urls = ["https://s3-media0.fl.yelpcdn.com/bphoto/test/l.jpg",
                "https://dynamic-media-cdn.tripadvisor.com/a/caption.jpg?w=300&h=300",
                "https://a.orstatic.com/ABCDEF123456mx.jpg",
                "https://a.orstatic.com/ABCDEF123456lv.jpg"]
        self.assertEqual(card_photos({"hero_photo_urls": urls}),
                         [urls[0][:-5] + "o.jpg", urls[1].split("?")[0] + "?w=800&h=500", urls[2]])

    def test_named_search_only_accepts_the_same_branch_once(self):
        from threading import Condition, Event
        from unittest.mock import Mock
        from tabetai.application.integration.combined import OtherSources
        from tabetai.ports.catalog import SearchQuery
        source = Mock()
        other = Mock(_primary_lookup={}, partners={}, _catalogs={"tripadvisor": source}, _query=SearchQuery(area="Paris"),
                     _market="FR", _cancel=Event(), _changed=Condition(), _named={})
        other.report.return_value = {"tripadvisor": "ok"}
        place = dict(name="Sample Cafe", geo={"lat": 48.85, "lng": 2.35}, address="10 Rue du Temple")
        row = dict(provider=MAP_SOURCE, url="map")
        source.listing.return_value = [dict(place, url="partner")]
        self.assertEqual(OtherSources._named_match(other, row, place)[0]["url"], "partner")
        self.assertEqual(OtherSources._named_match(other, row, place)[0]["url"], "partner")
        source.listing.assert_called_once()
        source.listing.return_value = [dict(place, url="far", geo={"lat": 48.91, "lng": 2.35})]
        self.assertFalse(OtherSources._named_match(other, dict(row, url="map2"), place))

    def test_small_photo_is_enhanced_once_and_full_width_webp_is_preserved(self):
        from tabetai.application.host.card_image import card_webp
        data = BytesIO()
        Image.new("RGB", (300, 200)).save(data, "JPEG")
        result = card_webp(data.getvalue(), hero=True)
        with Image.open(BytesIO(result)) as photo:
            self.assertEqual((photo.format, photo.size), ("WEBP", (600, 400)))
        data = BytesIO()
        Image.new("RGB", (800, 500)).save(data, "WEBP", lossless=True)
        self.assertEqual(card_webp(data.getvalue()), data.getvalue())

    def test_local_address_requires_verified_matching_numbered_street(self):
        row = {"address": "115 Dawes Road, 倫敦 英格蘭"}
        google = {"address": "115 Dawes Rd, London SW6 7DU"}
        self.assertEqual(venue_address(row, {"google": google}), row["address"])
        google["place_id"] = "verified"
        self.assertEqual(venue_address(row, {"google": google}), google["address"])
        for source in ("116 Dawes Rd, 倫敦", "115 Dawes Rd, 三樓", "115 Dawes Rd, Unit A"):
            self.assertEqual(venue_address({"address": source}, {"google": google}), source)

    def test_a_driver_gets_the_local_script_from_the_matched_place(self):
        def shown(source, local, **google):
            return venue_address({"address": source}, {"google": {"place_id": "verified", "address": local, **google}})
        thai = "17 ถ. ดินสอ แขวงวัดบวรนิเวศ เขตพระนคร กรุงเทพมหานคร 10200"
        korean = "서울특별시 마포구 연남동 561-4"
        road = "서울특별시 마포구 동교로 266"
        chinese = "香港中環皇后大道中99號"
        for source, local in (("17 Dinso Road, 曼谷 泰國", thai), ("17 Dinso Rd, Bangkok 10200", thai),
                              ("Dinso Road, Bangkok", thai),
                              ("561-4 Yeonnam-dong, Mapo-gu, 首爾 南韓", korean),
                              ("首爾特別市 麻浦區 延南洞 561-4", korean),
                              ("561-4 Yeonnam-dong, Mapo-gu, Seoul", road),  # Korea numbers one door by lot and by road
                              ("99 Queen's Road Central, 中環 香港", chinese)):
            with self.subTest(source=source):
                self.assertEqual(shown(source, local), local)
                self.assertEqual(shown(source, local, place_id=None), source)
        for source, local in (("19 Dinso Road, Bangkok", thai),  # another door
                              ("17 Dinso Road, 2nd Floor, Bangkok", thai),  # the unit would be lost
                              ("Shop 12, 99 Queen's Road Central, Hong Kong", chinese),
                              ("17 ถนนดินสอ กรุงเทพ", thai), ("서울 마포구 연남동 561-4", korean),
                              ("東京都台東区上野1-2-3", "東京都台東区上野１丁目２−３"),
                              ("99 Queen's Road Central, Hong Kong", "99 Queen's Road Central, Central, Hong Kong")):
            with self.subTest(kept=source):
                self.assertEqual(shown(source, local), source)

    def test_booking_card_and_itinerary_show_the_address_of_the_recommendation_card(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from tabetai.application.itinerary import _shop
        from tabetai.presentation.muse.receipt import _from_summary, render_success_card
        listed, local = "17 Dinso Road, 曼谷 泰國", "17 ถ. ดินสอ กรุงเทพมหานคร 10200"
        with TemporaryDirectory() as folder:
            path = Path(folder) / "summary.json"
            for row, wanted in (({"address": local, "place": {"address": listed}}, local),
                                ({"place": {"address": listed}}, listed)):  # a spare keeps only its identity
                path.write_text(json.dumps({"restaurants": [{"url": "u", **row}]}), encoding="utf-8")
                booking = {"url": "u"}
                _from_summary(booking, path)
                self.assertEqual(booking["address"], wanted)
            path.write_text(json.dumps({"restaurants": [{"url": "u", "address": "서울 1-2", "address_display": "首爾 1-2"}]}), encoding="utf-8")
            booking = {"url": "u", "name": "Shop"}
            _from_summary(booking, path)
            card = render_success_card(Namespace(lang="zh-TW", market="KR"), booking)
            self.assertIn(">首爾 1-2</span>", card)
            self.assertIn('data-copy="서울 1-2"', card)
        google = {"google": {"place_id": "verified", "address": local}}
        for row, info in (({}, {"address": listed, **google}), ({"address": listed}, google), ({"address": local}, {})):
            self.assertEqual(_shop(SimpleNamespace(name="Shop", data={"row": row, "info": info}))["address"], local)

    def test_a_matched_listing_lends_its_cover_and_a_menu_its_prices(self):
        from tabetai.application.integration.records import card_data
        from tabetai.domain.values import menu_price_range
        args = Namespace(lang="zh-TW", market="KR", date=None, time=None, people=None, budget=None)
        place = dict(name="예시식당", address="서울 마포구 서강로 46 1층", market="KR")
        guest = "https://t1.kakaocdn.net/local/kakaomapPhoto/review/one"
        cover = "https://ldb-phinf.pstatic.net/one.jpg"
        row = dict(place, provider="kakao", url="https://place.map.kakao.com/1", photo_url=guest)
        info = {"menu": [{"name": f"Dish {n}", "price": f"{n},000 KRW"} for n in (5, 9, 17, 23)]}
        match = dict(place, provider="naver", url="https://m.place.naver.com/restaurant/2/home", photo_url=cover)
        row, info = card_data(row, info, [match], args, "kakao", [])
        self.assertEqual(menu_price_range(info), "₩9,000–17,000")
        card = _render_card(1, row, info, None, args, "")
        self.assertIn(cover, card)
        self.assertNotIn(guest, card)
        self.assertIn("菜單 ₩9k–17k", card)

    def test_header_contract_for_every_registered_provider(self):
        from tabetai.application.host.card_assist import visible_items
        from tabetai.domain.values import venue_labels
        args = Namespace(lang="en", date=None, time=None, budget=None, people=None, market="GB")
        for provider in PLATFORMS:
            with self.subTest(provider=provider):
                row = dict(provider=provider, name="Sample", area_genre="London / ", price_text="$$",
                           url="https://example.org/shop", source_rating=4.93 * PLATFORMS[provider].rating_max / 5, source_reviews=123)
                info = dict(venue_alias="原名", categories=["Seafood"], description="Sample introduction")
                self.assertEqual(venue_labels(row, info), ("London", "Seafood"))
                fields = visible_items([(row, info, None)])
                self.assertIn(("Seafood", "venue_cuisine"), fields)
                card = _render_card(1, row, info, None, args, "")
                self.assertIn(card.count('class="st"'), (3, 4))
                self.assertIn('>Heat</span><span class="st-v">72</span>', card)
                self.assertNotIn('>Avg.</span><span class="st-v">—</span>', card)
                self.assertLess(card.index('<span data-source-label>原名</span>'), card.index('class="stat-strip'))
                self.assertIn('</h2><span data-source-label>原名</span>', card)
                self.assertIn('.card .venue-facts{display:flex;flex-direction:column;', card)
                plain = _render_card(1, dict(row, price_text=None), dict(info, venue_alias=None), None, args, "")
                self.assertIn('</span><b>Price unavailable</b>', plain)
                self.assertNotIn('class="sub-line"', plain)
                self.assertIn('class="venue-facts"', card)
                self.assertIn("Seafood", card)
                self.assertIn("Price level $$", card)
                self.assertLess(card.index('class="venue-facts"'), card.index('class="stat-strip'))
                self.assertLess(card.index('class="stat-strip'), card.index('class="intro"'))
                self.assertIn(".st-v{display:inline-flex;align-items:center;justify-content:center;gap:5px", card)
        self.assertEqual(venue_labels({"area_genre": "Quarter / Tapas / Small Plates"}, {}),
                         ("Quarter", "Tapas / Small Plates"))

    def test_manager_gallery_separates_reviews_and_large_source_budget(self):
        from tabetai.providers.adapters.catchtable import _detail_row
        from tabetai.domain.values import photo_source_limit
        host = "https://ugc-images.catchtable.co.kr/"
        photos = [host + "shop/manager/images/" + str(n) for n in range(4)]
        detail = _detail_row({"alias": "sample", "heroImages": [host + "rv/other", *photos]})
        self.assertEqual(detail["hero_photo_urls"], photos[:2])
        self.assertEqual(photo_source_limit(photos[0]), 4 * 1024 * 1024)
        self.assertEqual(photo_source_limit(host + "rv/other"), 1024 * 1024)

    def test_mixed_search_keeps_existing_sources_and_checks_remaining_catalogs(self):
        from threading import Condition, Event
        from unittest.mock import Mock
        from tabetai.application.integration.combined import OtherSources
        from tabetai.ports.catalog import SearchQuery
        place = dict(name="Sample House", name_ko="예시식당", geo={"lat": 37.5, "lng": 127.0})
        catalogs = {key: Mock() for key in ("naver", "tripadvisor", "opentable", "eatigo")}
        for key, catalog in catalogs.items():
            catalog.listing.return_value = [dict(place, provider=key, url="https://example.org/" + key)]
        existing = [{"provider": "catchtable", "url": "https://example.org/partner"}]
        other = Mock(_primary_lookup={"naver": catalogs["naver"]},
                     _catalogs={k: c for k, c in catalogs.items() if k != "naver"},
                     _query=SearchQuery(area="Seoul"), _market="KR", _cancel=Event(),
                     _changed=Condition(), _named={}, _confirmed={"shop": existing})
        other.report.return_value = {"tripadvisor": "ok", "opentable": "paused", "eatigo": "ok"}
        row = dict(provider="kakao", url="shop")
        more = OtherSources._named_match(other, row, place, {"catchtable", "eatigo"})
        self.assertEqual([x["provider"] for x in more], ["tripadvisor", "naver"])
        self.assertEqual(OtherSources.ready_matches(other, "shop"), existing + more)
        self.assertEqual(catalogs["naver"].listing.call_args.args[0].keyword, "예시식당")
        catalogs["opentable"].listing.assert_not_called()
        catalogs["eatigo"].listing.assert_not_called()

    def test_native_korean_alias_needs_the_same_door(self):
        from tabetai.domain.venue import same_place
        from tabetai.providers.adapters.kakao import _normalize_list_row
        source = dict(provider="naver", name="Sample", name_ko="예시식당", address="서울 관악구 장군봉1길 7 1층")
        match = _normalize_list_row(dict(id="123", name="봉천역맛집 예시식당", address=source["address"]))
        self.assertIs(same_place(source, match), True)
        self.assertIsNot(same_place(source, dict(match, address="서울 관악구 장군봉1길 8 1층")), True)

    def test_three_sources_have_separate_ratings_and_links(self):
        args = Namespace(lang="en", date=None, time=None, budget=None, people=None, market="KR")
        row = dict(name="Sample", provider="kakao", url="https://example.org/one", rating=4.3, reviews=10,
                   also_on=[dict(provider="naver", url="https://example.org/two", rating=4.5, reviews=12)])
        google = dict(place_id="id", url="https://example.org/three", rating=4.1, reviews=42)
        card = _render_card(1, row, {"google": google}, None, args, "")
        ledger = card.split('class="mp-panel"')[1].split("</details>")[0]
        footer = card.split('class="orig"')[1].split("</div>")[0]
        for path in ("one", "two", "three"):
            link = f'href="https://example.org/{path}"'
            self.assertIn(link, ledger)
            self.assertEqual(footer.count(link), 1)
        self.assertEqual([x.reviews for x in ratings(row, google=google)], [10, 12, 42])

class SharedHeaderAndMediaTest(TestCase):
    def test_station_duration_must_belong_to_the_displayed_stop(self):
        from tabetai.presentation.muse.common import _station_walk_html
        args = Namespace(lang="zh-TW")
        row = {"provider": "ikyu", "access_info": {"segments": [
            {"stations": ["新橋"], "walk_minutes": 2}, {"stations": ["內幸町"], "walk_minutes": 3}]}}
        self.assertIn("3分鐘", _station_walk_html(args, row, locality="內幸町"))
        self.assertNotIn("分鐘", _station_walk_html(args, row, locality="銀座"))

    def test_short_cuisine_and_distinct_branch(self):
        args = Namespace(lang="en", market="GB", budget=None, people=None, date=None, time=None)
        row = dict(provider="google_maps", name="A-B House -West", area_genre="London / Italian, Pizza, Bar",
                   url="https://example.org/x", branch_name="West")
        card = _render_card(1, row, {}, None, args, "")
        self.assertIn('<h2>A-B House</h2><span class="branch">West</span>', card)
        self.assertIn('London</div><div class="food-price"><span>Italian</span>', card)

    def test_rejected_menu_and_logo_cannot_return_from_a_cover(self):
        from tabetai.domain.values import card_photos
        board = "https://example.org/board.jpg"
        food = "https://example.org/soup.jpg"
        self.assertEqual(card_photos(dict(menu_photos=[board], hero_photo_url=board + "?w=640",
                                          hero_photo_urls=[food], photo_url=board),
                                     "https://example.org/logo.png"), [food])

    def test_repeated_banner_is_not_a_hero(self):
        from tabetai.application.host.card_image import card_webp
        banner = Image.new("RGB", (450, 240), "white")
        for x in (0, 150, 300):
            banner.paste("black", (x, 0, x+70, 240))
        buf = BytesIO()
        banner.save(buf, format="PNG")
        with self.assertRaisesRegex(ValueError, "artwork"):
            card_webp(buf.getvalue(), hero=True)
        self.assertTrue(card_webp(buf.getvalue()).startswith(b"RIFF"))

    def test_map_identity_arriving_after_ranking_collapses_only_proven_twins(self):
        from tabetai.application.recommendation.preparation import _unique_map_cards
        info = {"google": {"place_id": "venue"}}
        first = (dict(provider="google_maps", url="map", branch="West"), info)
        other = (dict(provider="tripadvisor", url="review", rating=4.3), info)
        conflict = (dict(provider="yelp", url="other", branch="East"), info)
        spare = (dict(provider="opentable", url="spare"), {})
        shown, links = _unique_map_cards([first, other, conflict, spare])
        self.assertEqual(shown, [first, conflict, spare])
        self.assertEqual(links["map"][0]["rating"], 4.3)
    def test_wrapped_menu_and_translatable_options(self):
        from tabetai.providers.adapters.tripadvisor import parse_menus
        from tabetai.application.host.card_assist import visible_items
        from tabetai.localization.translate import collect_pending

        item = {"title": "VTRnX0NvZmZlZV9EZHI=", "description": "Q0I1X19IVXM="}
        book = {"currency": "c2N4X0VVUl93VVA=", "sections": [{"items": [item, {"title": "Plain text"}]}]}
        menu = parse_menus({"providerMenuData": {"menu": [book]}})["menu"]
        self.assertEqual([m["name"] for m in menu], ["Coffee", "Plain text"])
        self.assertEqual(menu[0]["currency"], "EUR")
        self.assertFalse(menu[0]["desc"])
        menu[0]["options"] = [{"name": "Extra milk", "price_text": "€1"}]
        fields = visible_items([({"name": "Cafe"}, {"menu": menu}, None)])
        self.assertIn(("Extra milk €1", "description"), fields)
        pending, _ = collect_pending([("Lemon sage fritters", "menu_item")], "zh-TW")
        self.assertEqual(pending[0]["source"], "Lemon sage fritters")

    def test_notice_filter_preserves_plain_photos(self):
        from tabetai.application.host.card_image import _graphic
        photo = Image.new("RGB", (128, 96), "white")
        self.assertFalse(_graphic(photo))
        for y in range(3, 90, 7):
            photo.paste("black", (9, y, 114, y+2))
        self.assertTrue(_graphic(photo))

    def test_localized_branch_and_ward_identity(self):
        from tabetai.domain.venue import same_place
        a = dict(name="春兴烤鸭店南门店", address="朝阳区", geo={"lat": 39.9, "lng": 116.4})
        b = dict(a, name="春興烤鴨店(南門店)", address="5號朝阳区")
        self.assertTrue(same_place(a, b))
        self.assertFalse(same_place(a, dict(b, name="春興烤鴨店(東門店)")))


    def test_branch_suffix_needs_an_independent_map_label(self):
        from tabetai.domain.values import venue_branch

        row = dict(name="A-B House -West", branch_id="west", google_place_id="here")
        google = dict(place_id="here", url="https://www.google.com/maps/search/?query=A-B+House+West&query_place_id=here")
        self.assertEqual(venue_branch(row, {"google": google}), "West")
        self.assertEqual(venue_branch(dict(row, google_place_id="elsewhere"), {"google": google}), "")
        self.assertEqual(venue_branch(dict(row, name="A-B House -East"), {"google": google}), "")

    def test_pizzeria_labels_need_matching_street_and_telephone(self):
        from tabetai.domain.venue import same_place

        a = dict(name="Porta Verde Pizza Espressa", address="Via Roma 138, Roma",
                 telephone="0612345678", geo={"lat": 41.9, "lng": 12.5})
        b = dict(a, name="Porta Verde Pizzeria Restaurant", address="Via Roma, 138, Roma",
                 geo={"lat": 41.9006, "lng": 12.5})
        self.assertTrue(same_place(a, b))
        for change in [dict(address="Via Roma 139, Roma"), dict(telephone="0612345689"),
                       dict(name="Porta Verde Pizzeria Restaurant - North", address="Via Roma 138, interno 2")]:
            self.assertIsNot(same_place(a, dict(b, **change)), True)

    def test_menu_documents_do_not_count_as_dishes(self):
        from tabetai.domain.values import card_menu_items
        url = "https://example.org/menu.pdf"
        info = {"menu_files": [url], "menu": [{"name": "Outlet Menu", "files": [url], "url": url},
                                              {"name": "Grilled fish"}]}
        self.assertEqual(card_menu_items(info), [{"name": "Grilled fish"}])

    def test_four_figures_follow_the_leading_rating_and_reported_spend(self):
        from tabetai.providers.adapters.ifoodie import _normalize_row
        args = Namespace(lang="zh-TW", date=None, time=None, budget=None, people=None, market="JP")
        row = dict(provider="ikyu", name="Shop", url="https://example.org/shop",
                   rating=None, reviews=None, source_rating=4.85, source_reviews=61,
                   budget_dinner="10,000円〜11,999円")
        card = _render_card(1, row, {}, None, args, "")
        self.assertIn('>熱度</span><span class="st-v">66</span>', card)
        self.assertRegex(card, r'>平均</span><span class="st-v">.*?¥10k–12k</span>')
        row.update(source_rating=None, source_reviews=None, budget_dinner=None)
        card = _render_card(1, row, {}, None, args, "")
        self.assertEqual(card.count('class="st-v">—</span>'), 3)
        self.assertNotIn(">平均<", card)
        args.market = "TW"
        tw = _normalize_row(dict(id="123", name="Shop", avg_price=350))
        self.assertIn('>平均</span><span class="st-v">NT$350</span>', _render_card(1, tw, {}, None, args, ""))

    def test_spend_comes_from_whoever_states_an_amount_per_guest(self):
        from tabetai.application.integration.records import card_data
        args = Namespace(lang="zh-TW", date=None, time=None, budget=None, people=None, market="HK")
        row = dict(provider="eatigo", name="Shop", url="https://example.org/a", price_text="$$")
        other = dict(provider="openrice", name="Shop", url="https://example.org/b", proven=True, price_text="HK$101-200")

        def spend(info, matched=()):
            merged, info = card_data(row, info, list(matched), args, "eatigo", [])
            card = _render_card(1, merged, info, None, args, "")
            return (found := re.search(r">平均</span><span class=\"st-v\">.*?([^<>]+)</span>", card)) and found[1]

        self.assertIsNone(spend({}))  # a price level is no amount
        self.assertEqual(spend({}, [other]), "HK$101–200")
        self.assertEqual(spend({"google": {"price_range": "HK$50–100"}}, [other]), "HK$50–100")
        self.assertIsNone(spend({}, [dict(other, provider="hungry_hub")]))  # a package price
        self.assertIsNone(spend({}, [dict(other, state="failed")]))

    def test_a_price_taken_from_a_matched_page_keeps_its_platform(self):
        from tabetai.application.integration.combined import completed
        from tabetai.presentation.muse.recommendation import _guest_spend
        args = Namespace(lang="zh-TW", date=None, time=None, budget=None, people=None, meal=None, market="GB")
        info = completed({}, [dict(proven=True, provider="opentable", price_text="£26-40")])
        row = dict(provider="tripadvisor", name="Shop", url="https://example.org/a")
        self.assertEqual(_guest_spend(row, info, args), ("£26–40", "opentable"))

    def test_a_naver_list_cover_is_the_small_copy(self):
        from tabetai.providers.adapters.naver import _small_cover
        big = "https://ldb-phinf.pstatic.net/a.jpg"
        self.assertTrue(_small_cover({"photo_url": big})["photo_url"].startswith("https://search.pstatic.net/common/"))
        self.assertEqual(_small_cover({"photo_url": None}), {"photo_url": None})

    def test_verified_secondary_fills_missing_facts_without_replacing_prices(self):
        from tabetai.application.integration.records import card_data
        args = Namespace(lang="zh-TW", date=None, time=None, budget=None, people=None, market="TW")
        row = dict(provider="inline", name="Cafe", url="https://example.org/a", branch="West",
                   price_range="TWD 400-600")
        other = dict(provider="ifoodie", name="Cafe", url="https://example.org/b", proven=True,
                     average_price_text="TWD 300", hours="10:00–18:00", branch="West",
                     hero_photo_urls=["https://example.org/soup.jpg"])
        merged, info = card_data(row, {}, [other], args, "inline", [])
        self.assertEqual(info["average_provider"], "ifoodie")
        self.assertEqual(info["hours"], other["hours"])
        self.assertEqual(info["additional_photo_urls"], other["hero_photo_urls"])
        card = _render_card(1, merged, info, None, args, "")
        self.assertIn("NT$300", card)
        self.assertIn("NT$400", card)
        for bad in (dict(other, branch="East"), dict(other, state="failed")):
            _, rejected = card_data(row, {}, [bad], args, "inline", [])
            self.assertNotIn("average_price_text", rejected)
            self.assertNotIn("hours", rejected)
            self.assertNotIn("additional_photo_urls", rejected)
        _, primary = card_data(row, dict(average_price_text="TWD 500"), [other], args, "inline", [])
        self.assertEqual(primary["average_price_text"], "TWD 500")


class RatingDistributionCards(TestCase):
    def test_all_rating_scales_use_their_own_buckets(self):
        args = Namespace(lang="en", date=None, time=None, budget=None, people=None, market="SG")
        for source, facts in PLATFORMS.items():
            with self.subTest(source=source):
                row = dict(provider=source, name="Shop", market="SG", url="https://shop.example/",
                           rating=facts.rating_max*.6, reviews=100)
                for low, high, expected in ((50,50,"Ratings cluster at both ends"),(0,100,"Mostly top ratings")):
                    bins = [low]+[0]*(facts.rating_max-2)+[high]
                    info = {"review_counts_by_rating": bins,"rating_vote_count":100}
                    self.assertIn(expected, _render_card(1,row,info,None,args,""))
                info = {"reviews_recent":[{"rating":facts.rating_max}]*100}
                self.assertNotIn("Mostly top ratings", _render_card(1,row,info,None,args,""))

    def test_distribution_summary_survives_comparison_in_all_languages(self):
        from tabetai.domain.review_comparison import review_signals
        from tabetai.presentation.muse.compare import _comparison_tags, _compare_pill
        row = dict(rank=1, name="Shop", provider=MAP_SOURCE, rating=3, reviews=100)
        row["review_signals"] = review_signals(row, {"review_counts_by_rating": [50,0,0,0,50]})
        for lang, text in (("zh-TW","評分集中在高低兩端"),("zh-CN","评分集中在高低两端"),
                           ("en","Ratings cluster at both ends"),("ja","高評価と低評価に集中"),
                           ("ko","높은 평점과 낮은 평점에 집중"),("es","Las valoraciones se concentran en los extremos")):
            args = Namespace(lang=lang, budget=None, date=None, time=None)
            tags = _comparison_tags(row, args, {}, lambda _: None, _compare_pill)
            self.assertIn(text, tags)

    def test_rejected_sibling_cannot_supply_opinions_or_spend(self):
        from tabetai.application.integration.records import card_data
        args = Namespace(lang="zh-TW", date=None, time=None, budget=None, people=None, market="TW")
        row = dict(provider="inline", name="Shop", url="https://example.org/main", branch="West")
        west = dict(provider="ifoodie", name="Shop", url="https://example.org/west", branch="West",
                    proven=True, source_rating=4.1, source_reviews=0, average_price_text="TWD 230")
        east = dict(west, url="https://example.org/east", branch="East", source_rating=5,
                    source_reviews=999, average_price_text="TWD 999")
        for cases in ([west, east], [east, west]):
            merged, info = card_data(row, {}, cases, args, "inline", [])
            self.assertEqual(info["average_price_text"], "TWD 230")
            self.assertEqual(merged["also_on"], [dict(provider="ifoodie", url=west["url"], rating=4.1, reviews=0)])

    def test_late_map_duplicate_retains_the_secondary_spend(self):
        from tabetai.application.recommendation.preparation import _unique_map_cards
        from tabetai.application.integration.records import card_data
        args = Namespace(lang="zh-TW", date=None, time=None, budget=None, people=None, market="GB")
        info = {"google": {"place_id": "same"}}
        first = dict(provider="tripadvisor", name="Shop", url="https://example.org/first", price_range="$$")
        other = dict(provider="opentable", name="Shop", url="https://example.org/second", price_text="≤£25")
        _, matches = _unique_map_cards([(first, info), (other, info)])
        row, page = card_data(first, info, matches[first["url"]], args, "tripadvisor", [])
        self.assertEqual((page["spend_provider"], page["spend_text"]), ("opentable", "≤£25"))
        self.assertIn("≤£25", _render_card(1, row, page, None, args, ""))
