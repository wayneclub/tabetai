"""A few reviews must stand for many: recent, from real guests, across the score range. Fictional reviews."""
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.integration.combined import Routed
from tabetai.application.recommendation import reading
from tabetai.domain.reviews import SPECIFIC, digest, pages_wanted, specific
from tabetai.providers.adapters import hotpepper, tabelog

TODAY = date(2027, 1, 15)
DISHES = ("星鰻入口即化", "玉子燒帶蝦味", "湯頭有柚子香", "雞皮烤得酥脆", "牛舌切得很厚", "生啤泡沫細緻",
          "茶碗蒸放了松茸", "米飯偏硬有醋香", "蛤蜊湯鹹度剛好", "干貝炙燒過", "毛豆是現燙的", "布丁焦糖微苦")


def item(n, visit="2026/12", rating=4.0, text=None, author_reviews=50, author=None):
    return {"title": None, "rating": rating, "visit": visit, "author": author or f"a{n}", "author_reviews": author_reviews,
            "excerpt": text if text is not None else f"{DISHES[n % 12]}，{DISHES[(n // 12 + n * 5 + 1) % 12]}，{n}點入座"}


class DigestTest(TestCase):
    def test_half_a_year_is_enough_for_a_busy_place(self):
        _, basis = digest([item(n) for n in range(10)] + [item(20, "2026/03")], TODAY)
        self.assertEqual((basis["used"], basis["since"], basis["dropped"]), (10, "2026/12", {"old": 1}))

    def test_a_quiet_place_goes_back_a_year_and_older_ones_say_so(self):
        _, basis = digest([item(n, "2026/04") for n in range(6)] + [item(9, "2023/04")], TODAY)
        self.assertEqual((basis["used"], basis["since"], "older_than_a_year" in basis), (6, "2026/04", False))
        _, basis = digest([item(n, "2023/04") for n in range(4)], TODAY)
        self.assertTrue(basis["older_than_a_year"])

    def test_new_accounts_with_extreme_scores_and_repeats_are_left_out(self):
        rows = [item(n) for n in range(10)] + [
            item(11, rating=5.0, author_reviews=1), item(12, rating=1.0, author_reviews=2),
            item(13, rating=3.5, author_reviews=1), item(14, author="a3"), item(15, text=item(4)["excerpt"] + "！！")]
        _, basis = digest(rows, TODAY)
        self.assertEqual(basis["dropped"], {"new_author": 2, "repeated": 2})
        self.assertEqual(basis["used"], 11)

    def test_a_score_without_words_counts_but_is_never_a_sample(self):
        samples, basis = digest([item(n) for n in range(4)] + [item(8, rating=2.0, text="")], TODAY)
        self.assertEqual((basis["used"], basis["low"]), (5, 1))
        self.assertTrue(all(s["excerpt"] for s in samples))

    def test_samples_start_with_the_middle_then_the_lowest_and_highest(self):
        scores = [2.5, 3.0, 3.5, 3.5, 4.0, 4.0, 4.0, 4.5, 4.5, 5.0]
        samples, _ = digest([item(n, rating=score) for n, score in enumerate(scores)], TODAY)
        self.assertEqual(len(samples), 5)
        self.assertLessEqual(samples[1]["rating"], 3.0)
        self.assertGreaterEqual(samples[2]["rating"], 4.5)
        self.assertTrue(3.5 <= samples[0]["rating"] <= 4.0)

    def test_stock_praise_is_not_chosen_when_someone_says_more(self):
        self.assertLess(specific("味道非常美味。店員很親切，下次還想再來！謝謝您的招待。"), SPECIFIC)
        rows = [item(n, rating=4.0) for n in range(4)] + [item(9, rating=5.0, text="真的非常好吃！很滿意！")]
        self.assertNotIn("真的非常好吃！很滿意！", [s["excerpt"] for s in digest(rows, TODAY)[0]])

    def test_guide_copy_is_not_chosen_when_a_guest_says_more(self):
        for text in ("感謝您的觀看。 如果能夠關注、點讚和保存我的帖子，將會是我很大的鼓勵。",
                     "【餐廳介紹】 位於六本木的法式餐廳。主廚高中畢業後隨即投身料理界，先後在飯店磨練廚藝。",
                     "交通方式：從澀谷站步行5分鐘 營業時間：17:00~25:00 公休日：星期日"):
            self.assertLess(specific(text), SPECIFIC, text)
        self.assertGreater(specific("店主受到海外關注，草本調酒很有個性，吧檯的燈光偏暗"), SPECIFIC)

    def test_words_like_invited_do_not_exclude_a_guest(self):
        rows = [item(n) for n in range(3)] + [item(7, text="受朋友的邀請來到這裡，坐在吧檯看師傅切魚。謝謝招待")]
        self.assertEqual(digest(rows, TODAY)[1]["used"], 4)

    def test_nothing_usable(self):
        self.assertEqual(digest([], TODAY), ([], None))


BLOCK = '''<div class="rvw-item js-rvw-item-clickable-area"><a href="https://tabelog.com/rvwr/00{n}/">x</a>
<span class="rvw-item__rvwr-num">評論&nbsp;1,2{n}條</span><p class="c-rating-v3 c-rating-v3--val{score}"></p>
<span>2026/1{m} 訪問</span><span class="rvw-item__count-num">第 1 次</span>
<a class="rvw-item__title-target" href="/"><strong>標題{n}</strong></a>
<div class="rvw-item__rvw-comment rvw-item__rvw-comment--custom"><p>內容{n}<br />第二行...</p></div></div>'''


class ListPageTest(TestCase):
    URL = "https://tabelog.com/tw/tokyo/A1301/A130101/12345678/"

    def test_a_list_page_is_read_with_its_author_facts(self):
        found = tabelog.parse_review_list(BLOCK.format(n=1, m=2, score=35) + BLOCK.format(n=2, m=1, score=0))
        self.assertEqual({k: found[0][k] for k in ("title", "rating", "visit", "author", "author_reviews")},
                         {"title": "標題1", "rating": 3.5, "visit": "2026/12", "author": "001", "author_reviews": 121})
        self.assertIsNone(found[1]["rating"])

    def test_only_a_place_with_many_reviews_asks_for_two_pages_at_once(self):
        catalog = tabelog.TabelogCatalog()
        self.assertEqual([catalog.review_pages({"reviews": n}) for n in (None, 399, 400, 9000)], [1, 1, 2, 2])

    def test_a_list_page_is_asked_by_visit_date(self):
        with patch.object(tabelog, "fetch", return_value=BLOCK.format(n=1, m=2, score=35)) as fetch:
            self.assertEqual(len(tabelog.TabelogCatalog.reviews_on({"url": self.URL}, "tw", 2)), 1)
        self.assertIn("PG=2&srt=visit&sby=D", fetch.call_args.args[0])


class Catalog:
    """Twenty reviews on each page. A page in `late` arrives after the choice, one in `broken` never."""

    review_list = 20, 3

    def __init__(self, late=(), broken=(), at_once=2, visit=None):
        self.at_once, self.visit = at_once, visit or reading._today().strftime("%Y/%m")
        self.late, self.broken, self.asked = late, broken, []

    def review_pages(self, venue):
        return self.at_once

    def reviews_on(self, venue, locale, page):
        self.asked.append(page)
        if page in self.broken:
            raise OSError("no page")
        if page in self.late:
            sleep(0.8)
        return [item(n, self.visit, author=f"{page}-{n}", text=f"{chr(0x4e00 + page * 100 + n) * 3}{page}{n}") for n in range(20)]

    def enrich(self, row, locale, include_gallery):
        self.asked.append("place")
        return {"overview_reviews": []}


class ReadingTest(TestCase):
    ROW = {"url": "https://tabelog.com/tw/tokyo/A1301/A130101/12345678/"}

    def read(self, catalog, newest_s=0.5):
        run = SimpleNamespace(catalog=catalog, args=SimpleNamespace(muse_assist="x", locale="tw"), prepare_photos=None, others=None)
        reader = reading.Reader(run, SimpleNamespace(shortlist=False, menu_required=False), combined=False, requested_meal=None)
        with patch.object(reading, "REVIEWS_S", newest_s), patch.object(reading, "OLDER_S", 0.4):
            return reader.with_reviews([(self.ROW, reader.read(self.ROW))])[0][1]

    def test_every_page_that_arrives_is_used(self):
        self.assertEqual(self.read(Catalog())["review_basis"]["read"], 40)

    def test_topic_evidence_uses_arrived_pages_not_the_five_selected_snippets(self):
        from tabetai.domain.review_topics import strong_topics

        class Topics(Catalog):
            def reviews_on(self, venue, locale, page):
                rows = super().reviews_on(venue, locale, page)
                for n, row in enumerate(rows):
                    row["excerpt"] += "。服務很親切。" if n < 10 else "。上菜真的慢。"
                return rows

        catalog = Topics()
        info = self.read(catalog)
        self.assertEqual(info["review_basis"]["read"], 40)
        self.assertLessEqual(len(info["reviews_recent"]), 5)
        self.assertEqual(info["review_topics"][0]["sample_size"], 40)
        self.assertEqual(catalog.asked.count("place"), 1)
        self.assertCountEqual([page for page in catalog.asked if isinstance(page, int)], [1, 2])
        self.assertEqual([(t["topic"], t["polarity"], t["count"]) for t in strong_topics(info["review_topics"])],
                         [("service", "positive", 20), ("speed", "negative", 20)])
        self.assertNotIn("親切", str(info["review_topics"]))

    def test_the_first_page_can_ask_for_the_second(self):
        self.assertEqual(self.read(Catalog(at_once=1))["review_basis"]["read"], 40)

    def test_a_late_or_broken_older_page_does_not_lose_the_others(self):
        self.assertEqual(self.read(Catalog(broken=(2,)))["review_basis"]["read"], 20)

    def test_only_the_newest_page_is_worth_a_longer_wait(self):
        self.assertEqual(self.read(Catalog(late=(1,)), newest_s=2.0)["review_basis"]["read"], 40)
        self.assertEqual(self.read(Catalog(late=(2, 3)), newest_s=2.0)["review_basis"]["read"], 20)

    def test_without_the_newest_page_the_restaurant_page_is_kept(self):
        self.assertNotIn("review_basis", self.read(Catalog(late=(1,))))

    def test_the_restaurant_page_is_asked_first_and_older_reviews_last(self):
        catalog = Catalog()
        self.read(catalog)
        self.assertEqual(catalog.asked, ["place", 1, 2, 3][:len(catalog.asked)])

    def test_reviews_from_long_ago_end_the_reading(self):
        catalog = Catalog(at_once=1, visit="2020/01")
        self.assertTrue(self.read(catalog)["review_basis"]["older_than_a_year"])
        self.assertEqual(catalog.asked, ["place", 1])

    def thin(self, usable, late=()):
        class Thin(Catalog):
            def reviews_on(self, venue, locale, page):
                rows = super().reviews_on(venue, locale, page)
                if page == 1:
                    for row in rows[usable:]:
                        row["author_reviews"] = 1
                        row["rating"] = 5.0
                return rows
        return Thin(late=late)

    def timed(self, catalog):
        run = SimpleNamespace(catalog=catalog, args=SimpleNamespace(muse_assist="x", locale="tw"), prepare_photos=None, others=None)
        reader = reading.Reader(run, SimpleNamespace(shortlist=False, menu_required=False), combined=False, requested_meal=None)
        found = reader.read(self.ROW)
        begun = monotonic()
        with patch.object(reading, "REVIEWS_S", 2.0), patch.object(reading, "OLDER_S", 0.4):
            info = reader.with_reviews([(self.ROW, found)])[0][1]
        return info, monotonic() - begun, catalog

    def test_enough_reviews_on_the_first_page_do_not_wait_for_the_third(self):
        catalog = self.thin(12, late=(3,))
        info, waited, catalog = self.timed(catalog)
        self.assertLess(waited, 0.3)
        self.assertEqual(info["review_basis"]["read"], 40)
        self.assertIn(3, catalog.asked)

    def test_a_thin_first_page_still_waits_for_the_third(self):
        catalog = self.thin(8, late=(3,))
        info, waited, catalog = self.timed(catalog)
        self.assertGreaterEqual(waited, 0.35)
        self.assertEqual(info["review_basis"]["read"], 40)
        self.assertIn(3, catalog.asked)


class PlatformsTest(TestCase):
    def many(self, source, scores, **more):
        start = {"tabelog": 0, "ikyu": 300, "hotpepper": 600}[source]
        return [{**item(n, author=f"{source}{n}", rating=score, text="".join(chr(0x4e00 + (start + n) * 20 + k) for k in range(20)), **more),
                 "source": source} for n, score in enumerate(scores)]

    def test_each_platform_keeps_its_own_scale(self):
        rows = self.many("tabelog", [2.5, 3.0, 3.5, 3.6, 3.7, 4.0]) + self.many("ikyu", [4.0, 4.5, 5.0, 5.0, 5.0, 5.0])
        samples, basis = digest(rows, TODAY, "tabelog")
        self.assertEqual(basis["sources"], {"tabelog": {"used": 6, "median": 3.5, "low": 2}, "ikyu": {"used": 6, "median": 5.0, "low": 0}})
        self.assertEqual((basis["used"], basis["mean"], "median" in basis), (12, 3.38, False))
        self.assertEqual({s["source"] for s in samples}, {"tabelog", "ikyu"})
        self.assertIn((samples[1]["source"], samples[1]["rating"]), {("tabelog", 2.5), ("tabelog", 3.0), ("ikyu", 4.0)})

    def test_a_long_review_is_cut(self):
        long = "".join(chr(0x4e00 + n) for n in range(400))
        self.assertEqual(len(digest([item(1, text=long)], TODAY)[0][0]["excerpt"]), 161)

    def read(self, row, info, matches, catalogs):
        asked = []

        class Platform:
            def __init__(self, name, spec):
                self.name, self.review_list, self.rows = name, spec[0], spec[1]
                self.reviews_on_page = name in ("ikyu", "hotpepper")

            def review_pages(self, venue):
                return 1

            def reviews_on(self, venue, locale, page):
                asked.append((self.name, venue["url"], page))
                return self.rows

            def enrich(self, venue, locale, include_gallery):
                return info

        built = {name: Platform(name, spec) for name, spec in catalogs.items()}
        with ThreadPoolExecutor(2) as background:
            run = SimpleNamespace(
                catalog=Routed(built["tabelog"], built), args=SimpleNamespace(muse_assist="x", locale="tw"), prepare_photos=None,
                background=background, others=SimpleNamespace(matches=lambda *_: matches, report=lambda: {"ikyu": "ok"}))
            reader = reading.Reader(run, SimpleNamespace(shortlist=False, menu_required=False), combined=False, requested_meal=None)
            found = reader.read(row)
            sleep(0.2)
            return reader.with_reviews([(row, found)])[0][1], asked

    def strip(self, rows):
        return [{k: v for k, v in x.items() if k != "source"} for x in rows]

    def test_the_same_restaurant_elsewhere_adds_its_reviews(self):
        info, asked = self.read(
            {"url": "t"}, {"reviews_recent": [{"excerpt": "舊"}]}, [{"provider": "ikyu", "url": "i"}],
            {"tabelog": ((20, 3), self.strip(self.many("tabelog", [3.5] * 6))), "ikyu": ((20, 1), self.strip(self.many("ikyu", [5.0] * 6)))})
        self.assertEqual({k: v["used"] for k, v in info["review_basis"]["sources"].items()}, {"tabelog": 6, "ikyu": 6})
        self.assertEqual(sorted(asked), [("ikyu", "i", 1), ("tabelog", "t", 1)])

    def test_reviews_on_the_restaurant_page_cost_no_request(self):
        rows = self.strip(self.many("ikyu", [5.0] * 6))
        info, asked = self.read({"url": "i", "provider": "ikyu"}, {"reviews_recent": rows[:5], "reviews_read": rows}, [],
                                {"tabelog": ((20, 3), []), "ikyu": ((20, 1), rows)})
        self.assertEqual((info["review_basis"]["used"], asked), (6, []))

    def test_a_page_with_only_the_newest_ones_is_followed_by_the_list(self):
        rows = [{**x, "visit": reading._today().strftime("%Y/%m")} for x in self.strip(self.many("hotpepper", [4.0] * 8))]
        info, asked = self.read({"url": "h", "provider": "hotpepper"}, {"reviews_recent": rows[:3], "reviews_read": rows[:3]}, [],
                                {"tabelog": ((20, 3), []), "hotpepper": ((3, 2), rows[3:])})
        self.assertEqual((info["review_basis"]["used"], asked), (8, [("hotpepper", "h", 2)]))

    def test_a_platform_without_reviews_borrows_them(self):
        info, _ = self.read({"url": "c", "provider": "tablecheck"}, {"reviews_recent": []}, [{"provider": "ikyu", "url": "i"}],
                            {"tabelog": ((20, 3), []), "tablecheck": ((20, 1), []), "ikyu": ((20, 1), self.strip(self.many("ikyu", [5.0] * 6)))})
        self.assertEqual((info["review_basis"]["used"], info["reviews_recent"][0]["source"]), (6, "ikyu"))

    def test_a_slow_list_behind_a_good_page_is_not_awaited(self):
        def slow(*_):
            sleep(0.6)
            return []
        rows = [{**x, "visit": reading._today().strftime("%Y/%m")} for x in self.strip(self.many("hotpepper", [4.0] * 3))]
        catalog = SimpleNamespace(enrich=lambda *_, **__: {"reviews_recent": rows, "reviews_read": rows},
                                  review_list=(3, 2), reviews_on=slow, review_pages=lambda row: 1, reviews_on_page=True)
        row = {"url": "h"}
        run = SimpleNamespace(catalog=catalog, args=SimpleNamespace(muse_assist="x", locale="tw"), prepare_photos=None, others=None)
        reader = reading.Reader(run, SimpleNamespace(shortlist=False, menu_required=False), combined=False, requested_meal=None)
        found, begun = reader.read(row), monotonic()
        info = reader.with_reviews([(row, found)])[0][1]
        self.assertLess(monotonic() - begun, 0.4)
        self.assertEqual(info["review_basis"]["used"], 3)

    def test_a_hot_pepper_review_list_is_read(self):
        page = """<div class="reportCassette"><a href="/gourmetnotes/om001/">客</a><p>30代/男性・来店日：2026/10/16</p>
<span class="starRatingValue">4.0</span><div class="reportText">
<span class="text">唐揚げ定食でした。<br />また行きます。</span></div></div>"""
        self.assertEqual([{k: x[k] for k in ("rating", "visit", "author")} for x in hotpepper.parse_reports(page)],
                         [{"rating": 4.0, "visit": "2026/10", "author": "om001"}])
        self.assertIn("唐揚げ定食", hotpepper.parse_reports(page)[0]["excerpt"])
        asked = []
        shop = hotpepper.HotPepperCatalog(web_fetch_fn=lambda url, locale: asked.append(url) or page)
        shop.reviews_on({"url": "https://www.hotpepper.jp/strJ001234567/"}, "tw", 1)
        shop.reviews_on({"url": "https://www.hotpepper.jp/strJ001234567/"}, "tw", 2)
        self.assertEqual([url.split("/report/")[1] for url in asked], ["", "list_6/"])


class PagesWantedTest(TestCase):
    def pages(self, visit, count=20, **more):
        return pages_wanted([item(n, visit, text=f"{chr(0x4e00 + n) * 3}{n}", **more) for n in range(count)], TODAY)

    def test_the_dates_on_the_first_page_decide(self):
        self.assertEqual(self.pages("2027/01"), 2)  # a page a month: twenty more make enough
        self.assertEqual(self.pages("2026/11"), 2)  # a page in three months: one more ends the half year
        self.assertEqual(self.pages("2026/07"), 1)  # the first page already reaches back that far
        self.assertEqual(self.pages("2026/12", count=12), 1)  # there is no second page

    def test_a_page_with_few_usable_reviews_asks_for_more(self):
        rows = [item(n, "2027/01", text=f"{chr(0x4e00 + n) * 3}{n}", **({"author_reviews": 1, "rating": 5.0} if n < 8 else {}))
                for n in range(20)]
        self.assertEqual(pages_wanted(rows, TODAY), 3)
