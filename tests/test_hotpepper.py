import argparse
from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai import cli
from tabetai.application.search import availability
from tabetai.application.dietary import dishes
from tabetai.domain.ranking import _pick_course
from tabetai.domain.regional import FoodIntent
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import hotpepper

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "hotpepper"

WEB_SEARCH_HTML = """
<div>
  <a href="/strJ000000001/">Fixture Ginza Izakaya</a>
  <img src="https://imgfp.hotp.jp/IMGH/00/01/P000000001/P000000001_238.jpg">
</div>
"""

WEB_DETAIL_HTML = """
<html><head>
<title>Fixture Ginza Izakaya | ホットペッパーグルメ</title>
<script type="application/ld+json">
{"@type":"Restaurant","name":"Fixture Ginza Izakaya","servesCuisine":"居酒屋","telephone":"03-0000-0000","priceRange":"3500円","address":{"addressRegion":"東京都","addressLocality":"中央区","streetAddress":"銀座1-1-1"}}
</script>
</head><body></body></html>
"""

def _course_html(number, title, *lines, price=None, photo=None, coupon=""):
    """One course as the public page lays it out."""
    link = f"/strJ000000001/course_cnod{number}/"
    return f"""<li>
  <p class="courseCassetteTitle"><a href="{link}" onclick="location.href='{link}'">{title}</a></p>
  <div class="courseCassetteContent"><div class="courseCassetteContentInner"><div class="courseCassetteDetail">
    {f'<img src="{photo}" alt="">' if photo else ""}
    <ul class="summaryList">{"".join(f"<li>{line}</li>" for line in lines)}
      <li><p class="courseCassetteReserveLimit">予約締切：来店日の当日22時まで<br /></p></li>
      {f'<li class="coursePrice"><span class="priceNumber">{price}</span><span class="priceUnit">円</span></li>' if price else ""}
    </ul></div>
    <ul class="couponList"><li><a href="{link}cpnh01/"><span class="detail">{coupon}</span></a></li></ul>
  </div></div></li>"""


COURSE_PHOTO = "https://imgfp.hotp.jp/IMGH/00/02/P000000002/P000000002_238.jpg"
WEB_COURSE_HTML = '<ul class="courseList">' + _course_html(
    "01", "飲み放題付・季節の刺身コース", "旬の魚を楽しむコース", "コース品数：8品／利用人数：2～40名",
    price="5,000", photo=COURSE_PHOTO, coupon="8名様で1名様無料") + "</ul>"

WEB_FOOD_HTML = """
<ul class="menuList">
  <li><h4 class="title">特製だし巻き玉子</h4><p class="text">ふわふわの出汁巻き</p><p class="price">680円</p></li>
</ul>
"""


def _load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class SharedFormatTest(unittest.TestCase):
    """Courses and dishes use the words that the cards and the diet check read."""

    def test_each_course_is_read_once_with_its_own_link_and_price(self):
        page = "<ul>" + _course_html("01", "Aコース", "定番の肉", "コース品数：7品", price="3,300", photo=COURSE_PHOTO) \
            + _course_html("02", "Bコース", "コース品数：12品", price="4,400") \
            + _course_html("03", "お席のみのご予約", "利用人数：1名～", price="0", coupon="10％OFF") \
            + '</ul><div class="sideContent"><img src="https://imgfp.hotp.jp/IMGH/9/P9.jpg">' \
            + '<span class="priceNumber">9,999</span></div>'
        courses = hotpepper.parse_courses(page)
        self.assertEqual([(c["name"], c["price_jpy"], c["url"][-14:]) for c in courses],
                         [("Aコース", 3300, "course_cnod01/"), ("Bコース", 4400, "course_cnod02/"),
                          ("お席のみのご予約", None, "course_cnod03/")])
        self.assertEqual([c["photo_url"] for c in courses], [COURSE_PHOTO, None, None])
        self.assertEqual(courses[0]["summary"], "定番の肉 コース品数：7品")

    def test_a_lunch_course_is_not_offered_for_dinner(self):
        courses = hotpepper.parse_courses(_course_html("01", "【ランチタイム限定】焼肉食べ放題コース", price="2,739")
                                          + _course_html("02", "焼肉食べ放題コース", price="3,619"))
        self.assertEqual(_pick_course(courses, "dinner", None)["price_jpy"], 3619)
        self.assertEqual(_pick_course(courses, "lunch", None)["price_jpy"], 2739)

    def test_dishes_reach_the_diet_check(self):
        catalog = hotpepper.HotPepperCatalog(web_fetch_fn=lambda url, locale="tw": (
            '<li><h4 class="title">海老の天ぷら</h4><p class="price">1,280円（税込）</p></li>'
            '<li><h4 class="title">枝豆</h4><p class="price">時価</p></li>' if "/food/" in url
            else WEB_COURSE_HTML if "/course/" in url else WEB_DETAIL_HTML))
        info = catalog.detail("https://www.hotpepper.jp/strJ000000001/")
        self.assertEqual([(m["name"], m["price_jpy"]) for m in info["menu"]], [("海老の天ぷら", 1280), ("枝豆", None)])
        found = dishes(info, argparse.Namespace(allergy="shrimp", avoid=None, no_raw=False))
        self.assertIn("海老の天ぷら", found["conflict"])


def _card(number, name, label="上野"):
    return (f'<div class="shopDetailTop"><p class="parentGenreName">各国料理｜{label}</p>'
            f'<h3 class="shopDetailStoreName"><a href="/strJ00000000{number}/">{name}</a></h3></div>')


class ReviewTest(unittest.TestCase):
    def test_a_review_rating_is_a_number_or_absent(self):
        reviews = [{"reviewBody": f"Sample {n}", "reviewRating": {"ratingValue": value}} for n, value in enumerate(("4", "-", None))]
        page = '<script type="application/ld+json">' + json.dumps(
            {"@type": "Restaurant", "name": "Sample", "review": reviews}) + "</script>"
        info = hotpepper.parse_web_detail(page, "https://www.hotpepper.jp/strJ000000001/")
        self.assertEqual([r["rating"] for r in info["reviews_recent"]], [4.0, None, None])  # the ranking adds them up


class CombinedListingTest(unittest.TestCase):
    def test_only_the_results_are_read_not_what_the_page_adds(self):
        heading = '<h2 class="searchResultHeader">上野 | {}のグルメ・クーポン情報</h2>'
        page = ('<a href="/strJ000000008/">Promoted Place</a>' + heading.format("各国料理 | シュラスコ") + _card(1, "Real Place")
                + heading.format("各国料理") + _card(2, "Filler Place")
                + '<div class="recommendWrap">' + _card(3, "Recommended Place") + "</div>")
        self.assertEqual([r["name"] for r in hotpepper.parse_web_search(page)], ["Real Place"])
        full = heading.format("焼肉") + _card(1, "Real Place") + '<div class="recommendWrap">' + _card(3, "Other Place")
        self.assertEqual([r["name"] for r in hotpepper.parse_web_search(full)], ["Real Place"])

    def test_a_card_gives_its_position_and_survives_an_empty_second_label(self):
        page = (_card(1, "First Place").replace('"shopDetailTop"', '"shopDetailTop" data-lat="35.695509" data-lon="139.702141"')
                .replace("</p>", '</p><p class="parentGenreName"></p>') + _card(2, "Second Place"))
        first, second = hotpepper.parse_web_search(page)
        self.assertEqual(first["geo"], {"lat": 35.695509, "lng": 139.702141})
        self.assertEqual(first["area_genre"], "上野 / 各国料理")
        self.assertIsNone(second["geo"])

    def test_a_narrow_cuisine_uses_its_own_page(self):
        for genre, path in (("sushi", "G004/g042"), ("yakitori", "G004/g046"), ("tempura", "G004/MT00071"),
                            ("unagi", "G004/MT00070"), ("gyutan", "MT00144"), ("italian", "G006/g060")):
            self.assertEqual(self.listing("上野", genre)[1], [f"https://www.hotpepper.jp/SA11/Y015/X045/{path}/"])

    def listing(self, area, genre):
        asked = []

        def page(url, locale):
            asked.append(url)
            return WEB_SEARCH_HTML
        catalog = hotpepper.HotPepperCatalog(web_fetch_fn=page)
        try:
            return catalog.listing(SearchQuery(area=area, genre=genre, vacancy_date="2027-01-05")), asked
        except hotpepper.UnsupportedLookupError as error:
            return error.payload["reason"], asked

    def test_one_public_page_and_never_the_disallowed_search(self):
        rows, asked = self.listing("上野", "ramen")
        self.assertEqual(asked, ["https://www.hotpepper.jp/SA11/Y015/X045/G013/"])
        self.assertEqual(len(rows), 1)

    def test_later_pages_have_their_own_address_and_the_last_is_known(self):
        asked = []

        def page(url, locale):
            asked.append(url)
            return WEB_SEARCH_HTML + "<li>1/3ページ</li>"
        catalog = hotpepper.HotPepperCatalog(web_fetch_fn=page)
        query = SearchQuery(area="上野", genre="ramen")
        self.assertEqual(catalog.listing_page(query, 1)[1], 3)
        rows, last = catalog.listing_page(query, 2)
        self.assertEqual((len(rows), last), (1, 3))
        self.assertEqual(asked, ["https://www.hotpepper.jp/SA11/Y015/X045/G013/",
                                 "https://www.hotpepper.jp/SA11/Y015/X045/G013/bgn2/"])

    def test_a_search_without_a_cuisine_reads_one_page_of_bookable_places(self):
        asked = []
        page = (
            '<a href="/strJ000000009/"><script>banner_id[0]="J000000009";</script></a>'
            '<p class="parentGenreName">和食｜お初天神</p><a href="/strJ000000001/">架空亭</a>1/60ページ'
        )
        catalog = hotpepper.HotPepperCatalog(web_fetch_fn=lambda url, locale: asked.append(url) or page)
        rows, last = catalog.listing_page(SearchQuery(area="梅田"), 1)
        self.assertEqual([(r["name"], r["area_genre"]) for r in rows], [("架空亭", "お初天神 / 和食")])
        self.assertEqual((last, asked), (1, ["https://www.hotpepper.jp/SA23/Y300/net1/"]))

    def test_the_page_of_a_kind_settles_it_and_the_page_of_a_dish_does_not(self):
        def listed(genre, label):
            page = f'<p class="parentGenreName">{label}｜お初天神</p><a href="/strJ000000001/">架空亭</a>'
            catalog = hotpepper.HotPepperCatalog(web_fetch_fn=lambda url, locale: page)
            return catalog.listing_page(SearchQuery(area="梅田", genre=genre), 1)[0][0]

        self.assertTrue(listed("sushi", "和食")["word_listed"])
        self.assertNotIn("word_listed", listed("sushi", "居酒屋"))
        tempura = listed("tempura", "和食")  # a page of places that serve it
        self.assertNotIn("word_listed", tempura)
        intent = FoodIntent("tempura", {}, {}, {})
        self.assertEqual([intent.nearness(r) for r in (tempura, listed("tempura", "居酒屋"))], [1, 2])

    def test_a_list_without_a_page_count_is_one_page(self):
        catalog = hotpepper.HotPepperCatalog(web_fetch_fn=lambda url, locale: WEB_SEARCH_HTML)
        self.assertEqual(catalog.listing_page(SearchQuery(area="上野", genre="ramen"), 1)[1], 1)

    def test_no_exact_page_means_no_request(self):
        self.assertEqual(self.listing("上野", "buffet"), ("no_cuisine", []))
        self.assertEqual(self.listing("高松", "ramen"), ("no_area", []))  # no district near it is known

    def test_a_city_without_a_page_uses_the_district_at_its_centre(self):
        self.assertEqual(self.listing("福岡", "ramen")[1], ["https://www.hotpepper.jp/SA91/Y706/G013/"])  # 天神

    def test_a_whole_prefecture_has_its_own_page(self):
        for area, code in (("京都", "SA22"), ("東京", "SA11")):
            self.assertEqual(self.listing(area, "ramen")[1], [f"https://www.hotpepper.jp/{code}/G013/"])

    def test_known_places_have_their_own_district(self):
        for area, code in (("河原町", "SA22/Y432"), ("四条河原町", "SA22/Y432"), ("kiyamachi", "SA22/Y432/X902"),
                           ("先斗町", "SA22/Y433/X903"), ("祇園", "SA22/Y433/X432"), ("嵐山", "SA22/Y434/X868"),
                           ("宇治", "SA22/Y437/X871"), ("烏丸御池", "SA22/Y365/X863"), ("京都駅", "SA22/Y435/X434"),
                           ("kyoto/A2601/A260202", "SA22/Y365/X863"), ("赤坂", "SA11/Y045/X125"),
                           ("東京駅", "SA11/Y010/X030"), ("東京站", "SA11/Y010/X030"), ("大手町", "SA11/Y010/XA2P"),
                           ("心齋橋", "SA23/Y315/X350"), ("天神", "SA91/Y706/X702"), ("廣島", "SA74/Y600"),
                           ("國際通", "SA98/Y961"), ("奈良", "SA25/Y949")):
            self.assertEqual(self.listing(area, "ramen")[1], [f"https://www.hotpepper.jp/{code}/G013/"], area)

    def test_a_far_neighbour_is_not_the_place(self):
        self.assertEqual(self.listing("白川鄉", "ramen"), ("no_area", []))  # not 下呂
        self.assertEqual(self.listing("kyoto/A2601", "ramen"), ("no_area", []))  # the city, not its station


class AddressTest(unittest.TestCase):
    def test_a_street_that_holds_the_whole_address_is_not_added_to_the_city(self):
        def read(region, city, street):
            page = WEB_DETAIL_HTML
            for old, new in (("東京都", region), ("中央区", city), ("銀座1-1-1", street)):
                page = page.replace(old, new)
            return hotpepper.parse_web_detail(page, "https://www.hotpepper.jp/strJ000000001/")["address"]

        whole = "京都府京都市東山区見本町1-2"
        self.assertEqual(read("京都", "京都市東山区", whole), whole)
        self.assertEqual(read("京都", "京都市東山区", "見本町1-2"), whole)
        self.assertEqual(read("東京都", "東京都中央区", "銀座1-1-1"), "東京都中央区銀座1-1-1")
        self.assertEqual(read("東京都", "中央区", "銀座1-1-1"), "東京都中央区銀座1-1-1")


class HotPepperUrlTest(unittest.TestCase):
    def test_extracts_id_and_builds_official_handoff(self):
        url = "https://www.hotpepper.jp/strJ000000001/coupon/"
        self.assertTrue(hotpepper.is_hotpepper_url(url))
        self.assertEqual(hotpepper.hotpepper_id(url), "J000000001")
        self.assertEqual(hotpepper.canonical_url(url), "https://www.hotpepper.jp/strJ000000001/")
        self.assertEqual(hotpepper.booking_url(url, "tw"), "https://www.hotpepper.jp/strJ000000001/")

    def test_rejects_non_hotpepper_or_insecure_urls(self):
        self.assertFalse(hotpepper.is_hotpepper_url("http://www.hotpepper.jp/strJ000000001/"))
        self.assertFalse(hotpepper.is_hotpepper_url("https://evil.example/strJ000000001/"))
        self.assertFalse(hotpepper.is_hotpepper_url("https://user:pass@www.hotpepper.jp/strJ000000001/"))
        self.assertIsNone(hotpepper.hotpepper_id("https://restaurant.ikyu.com/116808/"))


class HotPepperWebTest(unittest.TestCase):
    def test_web_search_detail_courses_menus_and_vacancy(self):
        tomorrow = date.today() + timedelta(days=1)
        rdt = tomorrow.strftime("%Y%m%d")
        cal_html = f'<a href="/strJ000000001/course/?RDT={rdt}"><div class="multiLineList"><p class="cellNumber">{tomorrow.day}</p><p class="cellMark">◎</p></div></a>'

        def fake_web_fetch(url, locale="tw"):
            if "/course/" in url:
                return WEB_COURSE_HTML
            if "/food/" in url:
                return WEB_FOOD_HTML
            if "/strJ" in url:
                return WEB_DETAIL_HTML
            return WEB_SEARCH_HTML

        cat = hotpepper.HotPepperCatalog(
            web_fetch_fn=fake_web_fetch,
            web_xhr_fn=lambda origin, url: cal_html,
        )
        self.assertTrue(cat.supports_direct_lookup)

        rows = cat.search(SearchQuery(area="Ginza", keyword="izakaya", limit=5))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Fixture Ginza Izakaya")

        detail = cat.detail("https://www.hotpepper.jp/strJ000000001/", "tw")
        self.assertEqual(detail["name"], "Fixture Ginza Izakaya")
        self.assertEqual(len(detail["courses"]), 1)
        self.assertEqual(detail["courses"][0]["price_jpy"], 5000)
        self.assertEqual(len(detail["menu"]), 1)
        self.assertEqual(detail["menu"][0]["name"], "特製だし巻き玉子")

        vac = availability.vacancy(
            argparse.Namespace(
                name="Fixture Ginza Izakaya",
                url="https://www.hotpepper.jp/strJ000000001/",
                id=None,
                area="Ginza",
                date=tomorrow.isoformat(),
                time="19:00",
                people=2,
                days=1,
                locale="tw",
            ),
            catalog=cat,
        )
        self.assertFalse(vac["available"])
        self.assertEqual(vac["availability_status"], "unknown")
        self.assertEqual(vac["availability_reason"], "slots_not_listed")
        self.assertEqual(cat.calendar_mark({"id": "J000000001"}, tomorrow.isoformat(), 2), "◎")


class HotPepperCliTest(unittest.TestCase):
    def test_cli_routes_search_detail_and_vacancy_for_hotpepper(self):
        tomorrow = date.today() + timedelta(days=1)
        rdt = tomorrow.strftime("%Y%m%d")
        cal_html = f'<a href="/strJ000000001/course/?RDT={rdt}"><div class="multiLineList"><p class="cellNumber">{tomorrow.day}</p><p class="cellMark">○</p></div></a>'

        def fake_web_fetch(url, locale="tw"):
            if "/course/" in url:
                return WEB_COURSE_HTML
            if "/food/" in url:
                return WEB_FOOD_HTML
            if "/strJ" in url:
                return WEB_DETAIL_HTML
            return WEB_SEARCH_HTML

        with patch.dict(os.environ, {}, clear=True), patch.object(
            hotpepper, "fetch_web", side_effect=fake_web_fetch
        ), patch.object(hotpepper, "fetch_web_xhr", return_value=cal_html):
            buf = io.StringIO()
            with patch.object(sys, "argv", ["tabetai", "search", "--provider", "hotpepper", "--area", "Ginza"]), patch(
                "sys.stdout", buf
            ):
                cli.main()
            search_out = json.loads(buf.getvalue())
            self.assertEqual(search_out["status"], "ok")
            self.assertEqual(search_out["results"][0]["name"], "Fixture Ginza Izakaya")

            buf = io.StringIO()
            with patch.object(
                sys, "argv", ["tabetai", "detail", "--url", "https://www.hotpepper.jp/strJ000000001/"]
            ), patch("sys.stdout", buf):
                cli.main()
            detail_out = json.loads(buf.getvalue())
            self.assertEqual(detail_out["name"], "Fixture Ginza Izakaya")
            self.assertEqual(len(detail_out["courses"]), 1)
            self.assertEqual(len(detail_out["menu"]), 1)

            buf = io.StringIO()
            with patch.object(
                sys,
                "argv",
                ["tabetai", "vacancy", "--url", "https://www.hotpepper.jp/strJ000000001/", "--date", tomorrow.isoformat(), "--time", "19:00"],
            ), patch("sys.stdout", buf):
                cli.main()
            vac_out = json.loads(buf.getvalue())
            self.assertFalse(vac_out["available"])
            self.assertEqual(vac_out["availability_reason"], "slots_not_listed")

            buf = io.StringIO()
            with patch.object(
                sys,
                "argv",
                ["tabetai", "booking-check", "--url", "https://www.hotpepper.jp/strJ000000001/", "--date", tomorrow.isoformat(), "--time", "19:00"],
            ), patch("sys.stdout", buf):
                cli.main()
            bc_out = json.loads(buf.getvalue())
            self.assertEqual(bc_out["provider"], "hotpepper")
            self.assertTrue(bc_out["date_available"])
            self.assertEqual(bc_out["calendar_mark"], "○")
            self.assertEqual(bc_out["calendar_mark_code"], "instant_available")
            self.assertIn("有空位", bc_out["calendar_mark_meaning"])
            self.assertIsNone(bc_out["slot_available"])
            self.assertEqual(bc_out["availability_status"], "date_only")
            self.assertEqual(bc_out["slots"], [])
            self.assertEqual(len(bc_out["form"]["plans"]), 1)

    def test_search_forwards_official_filters_and_parses_rich_detail(self):
        seen_urls = []

        def fake_fetch(url, locale="tw"):
            seen_urls.append(url)
            return WEB_SEARCH_HTML

        cat = hotpepper.HotPepperCatalog(web_fetch_fn=fake_fetch)
        cat.search(SearchQuery(
            area="Shinjuku",
            genre="yakiniku",
            budget_min=3000,
            budget_max=6000,
            meal="dinner",
            private_room=True,
            non_smoking=True,
            counter=True,
            kid_friendly=True,
            ayce_food=True,
            ayce_drink=True,
            card_accepted=True,
        ))
        qs = seen_urls[0]
        for token in ("CBF=2001", "CBT=7001", "SLB=0", "SMK=1", "FCS=U002", "FCS=U003", "FCS=U004", "FCS=U033", "FCS=U012", "SIT=sit4"):
            self.assertIn(token, qs)

        rich_html = (
            '<html><head><script type="application/ld+json">'
            '{"@type":"Restaurant","name":"Rich HP","aggregateRating":{"ratingValue":"4.3","reviewCount":"114"},'
            '"review":[{"author":{"name":"Taro"},"datePublished":"2026-12-18","reviewBody":"Great meat","reviewRating":{"ratingValue":"5.0"}}]}'
            '</script></head><body><table>'
            '<tr><th>アクセス</th><td>新宿駅徒歩3分</td></tr>'
            '<tr><th>営業時間</th><td>17:00～23:00</td></tr>'
            '<tr><th>定休日</th><td>なし</td></tr>'
            '<tr><th>総席数</th><td>40席</td></tr>'
            '<tr><th>個室</th><td>あり</td></tr>'
            '<tr><th>禁煙・喫煙</th><td>全席禁煙</td></tr>'
            '</table></body></html>'
        )
        info = hotpepper.parse_web_detail(rich_html, "https://www.hotpepper.jp/strJ000000001/")
        self.assertEqual((info["rating"], info["reviews"]), (4.3, 114))
        self.assertEqual(info["access"], "新宿駅徒歩3分")
        self.assertEqual(info["seats"], "40席")
        self.assertEqual(len(info["reviews_recent"]), 1)

    def test_gallery_uses_photo_slide_xml(self):
        xml = (
            "<photoSlide><items>"
            "<item><photo>https://imgfp.hotp.jp/IMGH/95/28/P034409528/P034409528_480.jpg</photo></item>"
            "<item><photo>https://imgfp.hotp.jp/IMGH/24/34/P047752434/P047752434_480.jpg</photo></item>"
            "<item><photo>https://imgfp.hotp.jp/IMGH/95/28/P034409528/P034409528_480.jpg</photo></item>"
            "</items></photoSlide>"
        )
        seen = []
        cat = hotpepper.HotPepperCatalog(web_fetch_fn=lambda url, locale="tw": (seen.append(url) or xml))
        out = cat.gallery({"id": "J000767291", "url": "https://www.hotpepper.jp/strJ000767291/"}, "tw")
        self.assertEqual(seen, ["https://www.hotpepper.jp/s/flash/store_photo_slide/91/J000767291.xml"])
        self.assertEqual(len(out["photos"]), 2)

    def test_enrich_shortlist_respects_defer_courses(self):
        seen = []

        def fake_fetch(url, locale="tw"):
            seen.append(url)
            return WEB_DETAIL_HTML

        cat = hotpepper.HotPepperCatalog(web_fetch_fn=fake_fetch)
        venue = {"id": "J000000001", "url": "https://www.hotpepper.jp/strJ000000001/"}
        info = cat.enrich_shortlist(venue, "tw", defer_courses=True)
        self.assertEqual(seen, ["https://www.hotpepper.jp/strJ000000001/"])
        self.assertTrue(info["_courses_deferred"])
        self.assertTrue(info["_menus_deferred"])
        self.assertEqual((info["courses"], info["course_count"]), ([], 0))

        seen.clear()
        info2 = cat.enrich_shortlist(venue, "tw", defer_courses=False)
        self.assertEqual(
            sorted(seen),
            [
                "https://www.hotpepper.jp/strJ000000001/",
                "https://www.hotpepper.jp/strJ000000001/course/",
            ],
        )
        self.assertFalse(info2.get("_courses_deferred"))
        self.assertTrue(info2["_menus_deferred"])

    def test_calendar_parses_rtm_links_and_course_stock_by_time(self):
        # ajaxCalendar appends &RTM=1900 after RDT=YYYYMMDD when filtered by time.
        cal_html = (
            '<a href="/strJ000000001/course/rpn2/?RDT=20270115&RTM=1900">'
            '<p class="cellMark">◎</p></a>'
            '<a href="/strJ000000001/course/rpn2/?RDT=20270116&amp;RTM=1900">'
            '<p class="cellMark">□</p></a>'
        )
        self.assertEqual(hotpepper.parse_calendar(cal_html), {"20270115": "◎", "20270116": "□"})
        self.assertEqual(hotpepper.describe_calendar_mark("□")[0], "request_only")

        seen_xhr = []
        stock_html = (
            '<span class="seatTypeName">カップルシート</span>'
            '<a href="https://www.hotpepper.jp/strJ000000001/yoyaku/reserve/20270115_1900_rpn2_cnod01_rsi1/" '
            'class="reservationBtn">予約する</a>'
        )

        def fake_xhr(origin, url):
            seen_xhr.append(url)
            if "ajaxCourseFullDateStock" in url:
                return stock_html
            return cal_html

        cat = hotpepper.HotPepperCatalog(
            web_fetch_fn=lambda url, locale="tw": WEB_COURSE_HTML,
            web_xhr_fn=fake_xhr,
        )
        args = argparse.Namespace(
            url="https://www.hotpepper.jp/strJ000000001/",
            id=None,
            date="2027-01-15",
            time="19:00",
            people=2,
            locale="tw",
            plan_id="cnod01",
        )
        out = hotpepper.booking_check(args, catalog=cat)
        self.assertTrue(any("RTM=1900" in u for u in seen_xhr if "ajaxCalendar" in u))
        self.assertTrue(any("CN=d01" in u and "RTM=1900" in u for u in seen_xhr if "ajaxCourseFullDateStock" in u))
        self.assertEqual((out["availability_status"], out["slot_available"]), ("available", True))
        self.assertEqual(out["slots"][0]["seats"], ["カップルシート"])
        self.assertIn("/yoyaku/reserve/20270115_1900_rpn2_cnod01_rsi1/", out["form_url"])

        # □ (request_only) is not falsely reported as unavailable/full.
        req_args = argparse.Namespace(**{**vars(args), "date": "2027-01-16", "plan_id": None})
        req_out = hotpepper.booking_check(req_args, catalog=cat)
        self.assertEqual((req_out["calendar_mark"], req_out["date_available"], req_out["availability_status"]),
                         ("□", None, "unknown"))

    def test_selectable_times_and_nearby_time_probing(self):
        payload = json.dumps({
            "reserveTimeList": [
                {"label": "11:30", "value": "1130"},
                {"label": "...", "value": ""},
                {"label": "18:00", "value": "1800"},
                {"label": "18:15", "value": "1815"},
                {"label": "18:30", "value": "1830"},
                {"label": "18:45", "value": "1845"},
                {"label": "19:00", "value": "1900"},
                {"label": "19:15", "value": "1915"},
                {"label": "19:30", "value": "1930"},
                {"label": "19:45", "value": "1945"},
                {"label": "20:00", "value": "2000"},
                {"label": "20:30", "value": "2030"},
            ]
        })
        times = hotpepper.parse_selectable_times(payload)
        self.assertNotIn("...", times)
        self.assertEqual(hotpepper._nearby_times("19:00", times), ["18:00", "18:30", "19:30", "20:00"])

        cal_html = '<a href="/strJ000000001/course/rpn2/?RDT=20270115"><p class="cellMark">◎</p></a>'
        seen_rtm = []

        def fake_xhr(origin, url):
            if "ajaxChangeCalendarDate" in url:
                return payload
            if "ajaxCourseFullDateStock" in url:
                rtm = url.split("RTM=")[1].split("&")[0]
                seen_rtm.append(rtm)
                if rtm == "1930":
                    return (
                        '<span class="seatTypeName">テーブル</span>'
                        '<a href="https://www.hotpepper.jp/strJ000000001/yoyaku/reserve/20270115_1930_rpn2_cnod01_rsi1/" '
                        'class="reservationBtn">予約する</a>'
                    )
                return '<div class="noSeat">満席</div>'
            return cal_html

        cat = hotpepper.HotPepperCatalog(
            web_fetch_fn=lambda url, locale="tw": WEB_COURSE_HTML,
            web_xhr_fn=fake_xhr,
        )
        args = argparse.Namespace(
            url="https://www.hotpepper.jp/strJ000000001/",
            id=None,
            date="2027-01-15",
            time="19:00",
            people=2,
            locale="tw",
            plan_id="cnod01",
        )
        out = hotpepper.booking_check(args, catalog=cat)
        self.assertEqual((out["availability_status"], out["slot_available"]), ("unavailable", False))
        self.assertEqual(seen_rtm, ["1900", "1800", "1830", "1930", "2000"])
        self.assertEqual([s["time"] for s in out["slots"]], ["19:30"])
        self.assertIn("19:30", out["note"])
