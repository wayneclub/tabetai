"""One restaurant, honest states and comparable ratings across platforms. Offline."""

import json
import os
import re
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import test_combined as muse
import test_combined_ranking as ranking
from tabetai.application.host.host_exchange import shown_places
from tabetai.application.integration.booking_compare import compare_booking
from tabetai.application.integration.combined import OtherSources, Routed, distinct
from tabetai.application.workspace.waitlist import _compared, waitlist
from tabetai.domain.discovery_rank import reputation
from tabetai.ports.catalog import SearchQuery
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.options import pick_options
from tabetai.providers import registry
from tabetai.providers.transport.cooldown import Cooldown
from tabetai.providers.transport.errors import status_error

os.environ["TABETAI_GOOGLE"] = "0"  # no test may reach Google

PIN = {"lat": 35.67, "lng": 139.76}
FACTS = {"geo": PIN, "telephone": "03-1111-2222", "address": "中央区銀座7-5-5", "venue_alias": "架空亭"}
WHEN = {"date": "2027-01-15", "time": "19:00", "people": 2, "locale": "tw", "area": "銀座"}


def refused(code=403):
    return status_error("", code, "no", None)


class OneRestaurantTest(TestCase):
    """A main list row may have only a translated name, so the page settles who it is."""

    def item(self, provider, name, info=FACTS, **row):
        row = {"name": name, "url": f"https://{provider}.example/{name}", **row}
        return ({**row, **({"provider": provider, "unrated": True} if provider != "main" else {})}, info)

    def test_the_main_page_takes_over_unless_only_the_other_has_seats(self):
        def main_first(row):
            return bool(row.get("available_times")), not row.get("unrated")

        elsewhere, main = self.item("seller", "架空亭"), self.item("main", "Kakutei")
        self.assertEqual(distinct([elsewhere, main], prefer=main_first), [main])
        self.assertEqual(distinct([elsewhere, main]), [elsewhere])
        seats = self.item("seller", "架空亭", available_times=["19:00"])
        self.assertEqual(distinct([main, seats], prefer=main_first), [seats])

    def test_unproven_or_unread_places_stay(self):
        branch = {**FACTS, "geo": {"lat": 35.70, "lng": 139.70}, "telephone": "03-3333-4444", "address": ""}
        for info in (branch, {"_enrich_failed": True}):
            items = [self.item("main", "Kakutei"), self.item("seller", "架空亭", info)]
            self.assertEqual(distinct(items), items)

    def test_one_card_in_a_whole_run(self):
        case, real = ranking.CombinedRankingTest(), ranking.recommend
        self.addCleanup(case.doCleanups)

        class Same(ranking.Seller):
            def listing(self, query):
                return [dict(super().listing(query)[0], name="架空亭", geo=PIN, rating=4.5, reviews=30)]

            def enrich_shortlist(self, row, locale, **_):
                return dict(FACTS, name="架空亭", url=row["url"], online_booking=True)

        def read(row, locale, **_):
            return dict(FACTS, hero_photo_url="https://img.example/a.jpg") if row["name"] == "Kakutei" else {"online_booking": True}

        def run(args, catalog, **kwargs):
            catalog._main.enrich_shortlist = read
            return real(args, catalog=catalog, **kwargs)

        rows = [ranking.main_row(i) for i in range(8)]
        rows[7]["name"] = "Kakutei"
        with patch.object(ranking, "recommend", run):
            found = case.run_with(Same(1), rows)
        same = [r for r in found if r["phone"] == FACTS["telephone"]]
        self.assertEqual([(r["provider"], len(r["also_on"])) for r in same], [("tabelog", 1)])
        self.assertEqual({k: same[0]["also_on"][0].get(k) for k in ("rating", "reviews")}, {"rating": 4.5, "reviews": 30})
        html = Path(same[0]["card_html"]).read_text(encoding="utf-8")
        self.assertRegex(html, r"<b>4\.50</b><span>30 ")
        self.assertRegex(html, r'aria-label="(?:Match|推薦度) \d+"')
        self.assertEqual(len(found), 5)

    def test_a_place_shown_before_stays_away_under_another_address(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp)
            place = {"name": "Kakutei", **FACTS}
            summary = {"restaurants": [{"url": "a", "place": place}], "query": {"shown_places": [{"name": "older"}]}}
            (run / "s.json").write_text(json.dumps(summary), encoding="utf-8")
            (run / "delivery.json").write_text(json.dumps({"summary": str(run / "s.json")}), encoding="utf-8")
            shown = shown_places([run])
        self.assertEqual(shown, [place, {"name": "older"}])
        row = {"name": "架空亭", "url": "https://seller.example/1", "area_genre": "銀座 / 鮨", "geo": PIN}
        for known, count in (((), 1), (shown, 0)):
            others = OtherSources({"seller": Mock(spec=["listing"], listing=lambda q: [row])}, SearchQuery(), shown=known)
            others.arrived(1)
            self.assertEqual(len(others.new_places([])), count)
        self.assertEqual(distinct([self.item("seller", "架空亭")], shown=shown), [])


class HonestStatesTest(TestCase):
    def seller(self, *names, slots=("19:00",)):
        rows = [{"id": n, "name": n, "url": f"https://seller.example/{i}"} for i, n in enumerate(names)]
        catalog = Mock(spec=["search", "detail"])
        catalog.search.return_value = rows
        catalog.detail.side_effect = lambda url, locale: {**FACTS, "name": names[int(url[-1])], "url": url}
        seen = []

        def check(args):
            seen.append(args)
            return {**vars(args), "slots": list(slots), "availability_status": "available", "form_url": args.url}

        return (catalog, check), seen

    def compare(self, seller, name="架空亭", error=None):
        main = Mock(spec=["search", "detail"])
        main.detail.side_effect = error or refused(429)
        args = Namespace(url="https://tabelog.com/x", name=name, plan_id="p1", cookie_file="secret", **WHEN)
        return compare_booking(args, providers={"tabelog": (main, None), "seller": seller})

    def test_other_platforms_answer_when_the_main_page_is_limited(self):
        seller, seen = self.seller("架空亭")
        found = self.compare(seller)
        self.assertEqual(found["providers"]["tabelog"]["state"], "paused")
        self.assertEqual(found["available_providers"], ["seller"])
        self.assertFalse(found["identity"]["confirmed"])
        self.assertIsNone(seen[0].plan_id)
        self.assertIsNone(seen[0].cookie_file)

    def test_an_unclear_name_keeps_the_original_error(self):
        for names, asked in ((("架空亭 銀座店", "架空亭 新宿店"), "架空亭"), (("別の店",), "架空亭"), (("架空亭",), None)):
            seller, _ = self.seller(*names)
            with self.assertRaises(OSError):
                self.compare(seller, asked)

    def test_no_answer_is_not_full(self):
        def state(seats=None, **result):
            return {"status": "ok", "seats": {"state": seats}, **result}

        error = {"status": "error", "state": "refused"}
        for providers, status, reason in (
            ({"a": error, "b": error}, "unknown", "provider_error"),
            ({"a": state("unavailable"), "b": error}, "unavailable", "slots_not_listed"),
            ({"a": state("day_available")}, "unknown", "seats_not_confirmed"),
            ({"a": state("nearby_available")}, "unavailable", "slots_not_listed"),
        ):
            found = _compared({"providers": providers}, {"url": "u"})
            self.assertEqual((found["availability_status"], found["availability_reason"]), (status, reason))
            self.assertEqual("b" in found.get("unchecked_providers", {}), "b" in providers)

    def test_a_watch_never_books_a_place_known_only_by_name(self):
        with TemporaryDirectory() as tmp:
            base = dict(file=str(Path(tmp) / "w.json"), index=None, plan=None, note=None, provider=None, also="all")
            entry = dict(name="架空亭", url="https://tabelog.com/x", **WHEN)
            waitlist(Namespace(wait_cmd="add", **base, **entry), check_availability=None)
            answers = {"available_providers": ["seller"], "providers": {"seller": {}}, "identity": {"confirmed": False}}
            row = waitlist(Namespace(wait_cmd="check", **base, **entry), check_availability=None,
                           check_also=lambda *_: answers)["results"][0]
        self.assertEqual((row["available"], row["action"]), (False, "ask_user_to_confirm_place"))

    def test_a_refusal_is_remembered_only_for_automatic_searches(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"TABETAI_CACHE_DIR": tmp}):
            registry.resolve("ikyu").note(refused())
            catalogs, states = registry.beside("tabelog")
            self.assertEqual((states.get("ikyu"), "ikyu" in catalogs), ("refused", False))
            self.assertFalse(registry.booking_sources()["ikyu"][0].refused)
            self.assertFalse(registry.booking_sources("ikyu")["ikyu"][0].refused)
            self.assertTrue(registry.booking_sources("tabelog")["ikyu"][0].refused)
            self.assertEqual(Cooldown("ikyu").remaining(), 0)
            later = Cooldown("ikyu", clock=lambda: __import__("time").time() + 1801)
            self.assertFalse(later.refused())

    def test_a_refused_page_changes_the_state_of_its_platform(self):
        for error, state in ((refused(), "refused"), (OSError("slow"), "ok")):
            seller = ranking.Seller(1, error=error)
            others = OtherSources({"seller": seller}, SearchQuery())
            others.arrived(1)
            with self.assertRaises(OSError):
                Routed(Mock(), {"seller": seller}, others).enrich_shortlist({"provider": "seller", "name": "x"}, "tw")
            self.assertEqual(others.report()["seller"], state)


class ComparableRatingsTest(TestCase):
    def test_a_good_place_in_a_good_list_beats_no_rating(self):
        rows = [dict(rating=3.7 + i * 0.02, reviews=1500) for i in range(16)] + [dict(provider="new", unrated=True)]
        reputation(rows, "main", {"main": (3.4, 4.1)})
        quality = [r["reputation"]["quality"] for r in rows]
        self.assertEqual(sorted(quality[:16]), quality[:16])
        self.assertGreater(quality[4], quality[16])
        self.assertLess(quality[16], 0.5)

    def test_cards_name_the_platform_of_a_rating(self):
        rows = [dict(rank=1, name="甲", provider="ikyu", source_rating=4.7, source_reviews=30, score=70),
                dict(rank=2, name="乙", provider="tabelog", rating=3.7, reviews=200, score=69),
                dict(rank=3, name="丙", provider="tablecheck", score=50)]
        labels, args = {"ikyu": "一休.com"}, Namespace(lang="zh-TW")
        self.assertEqual(pick_options(args, rows, 0, labels)[:3], ["甲 一休.com ★4.7", "乙 ★3.7", "丙"])
        with TemporaryDirectory() as tmp:
            path, _ = _write_compare({"restaurants": rows}, tmp, args, provider_names=labels)
            shown = re.sub(r"<[^>]+>", "", Path(path).read_text(encoding="utf-8").split("</style>")[-1])
        self.assertEqual(re.findall(r"(?:一休.com )?\d\.\d\d", shown), ["一休.com 4.70", "3.70"])
        self.assertEqual(shown.count("Tabelog 評分未查到"), 1)

    def test_the_same_label_settles_the_cuisine_on_every_platform(self):
        case = muse.WholeRunTest()
        self.addCleanup(case.doCleanups)
        rows = [{**muse.row("tablecheck", f"川島{i}", muse.HERE), "area_genre": genre, "rating": 4.9, "reviews": 3000}
                for i, genre in enumerate(["上野 / 拉麵"] * 3 + ["上野 / 日本料理"] * 3)]
        with TemporaryDirectory() as tmp, patch("tabetai.application.host.card_assist.GAPS", 1000):
            _, _, root = case.go(tmp, "a", case.Other(rows))
            asked = json.loads((root / "host/decision.json").read_text(encoding="utf-8"))["candidates"]
        found = {c["area_genre"]: c["category"] for c in asked if c.get("provider") == "tablecheck"}
        self.assertEqual(found, {"上野 / 拉麵": "ramen", "上野 / 日本料理": "unclear"})


class PackedListTest(TestCase):
    def test_a_packed_reply_is_asked_for_and_read(self):
        import gzip
        import io

        from tabetai.providers.adapters import tablecheck

        plain, sent = json.dumps({"shops": ["店"] * 500}).encode(), []

        class Reply(io.BytesIO):
            headers, status = {"Content-Encoding": "gzip"}, 200

        def reply(request, timeout):
            sent.append(request.get_header("Accept-encoding"))
            return Reply(gzip.compress(plain))

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with (
            patch.dict(os.environ, {"TABETAI_CACHE_DIR": tmp.name}),
            patch("tabetai.providers.transport.paced.keepalive.warm_host"),
            patch("urllib.request.urlopen", side_effect=reply),
        ):
            catalog = tablecheck.TableCheckCatalog(api_key="")
            self.assertEqual(len(catalog._request("https://example.test/", {}, 5)["shops"]), 500)
        self.assertEqual(sent, ["gzip"])
        self.assertEqual(len(tablecheck._body(Reply(gzip.compress(plain)), 100)), 100)


class LiveComparisonFindingsTest(TestCase):
    """Each case was a wrong answer about a real restaurant."""

    def check(self, seats, courses, **overrides):
        from tabetai.providers.adapters import booking

        def slots(rst_id, date, people, locale="tw", plan_id=None, seat_only=True):
            return [{"time": t, "form_url": None} for t in (seats if seat_only else courses)]

        args = Namespace(**{"url": None, "id": "1", **WHEN, **overrides})
        with patch.object(booking, "vacancy_slots", side_effect=slots) as read, \
                patch.object(booking, "vacancy_dates", return_value=[]):
            return booking.booking_check(args), read.call_count

    def test_a_course_only_place_is_not_full(self):
        for seats, courses, free, needed, reads in (
            ([], ["18:00", "19:00"], True, True, 2),
            (["19:00"], ["19:00"], True, False, 1),
            (["18:00"], ["18:00", "19:00"], True, True, 2),
            (["18:00"], ["18:00"], False, False, 2),
        ):
            found, count = self.check(seats, courses)
            self.assertEqual((found["slot_available"], found.get("course_required", False), count), (free, needed, reads))
        found, _ = self.check([], ["19:00"], time=None)
        self.assertEqual((len(found["slots"]), found["course_required"]), (1, True))

    def test_a_watch_asks_before_taking_a_course(self):
        both = {"a": {"course_required": True, "form_url": "a"}, "b": {"form_url": "b"}}
        for providers, action, url in ((both, "book_immediately_then_notify", "b"),
                                       ({"a": both["a"]}, "ask_user_to_choose_course", "a")):
            with TemporaryDirectory() as tmp:
                base = dict(file=str(Path(tmp) / "w.json"), index=None, plan=None, note=None, provider=None, also="all")
                entry = dict(name="架空亭", url="u", **WHEN)
                waitlist(Namespace(wait_cmd="add", **base, **entry), check_availability=None)
                answers = {"available_providers": list(providers), "providers": providers}
                row = waitlist(Namespace(wait_cmd="check", **base, **entry), check_availability=None,
                               check_also=lambda *_, found=answers: found)["results"][0]
            self.assertEqual((row["available"], row["action"], row["booking_url"]), (True, action, url))

    def test_afternoon_tea_is_not_dinner(self):
        from tabetai.domain.course_rules import exclusion

        tea = {"name": "TEA", "meal": "teatime"}
        self.assertEqual([exclusion(tea, None, t, 2) for t in ("11:30", "15:00", "19:00")], ["meal", None, "meal"])

    def test_a_joined_name_is_searched_again_by_its_japanese_part(self):
        from tabetai.application.integration.booking_compare import _find_match

        asked = []

        def search(query):
            asked.append(query.keyword)
            return [{"url": "u", **target}] if query.keyword == "カクウ テイ" else []

        target = {"name": "KAKU / TEI カクウ / テイ", "address": FACTS["address"], "geo": PIN, "telephone": "0311112222"}
        self.assertEqual(_find_match(target, Mock(spec=["search"], search=search), "銀座", "tw")["url"], "u")
        self.assertEqual(asked, [target["name"], "カクウ テイ"])

    def test_facts_read_earlier_still_prove_the_place(self):
        states = HonestStatesTest()
        for facts, matched in ((FACTS, True), ({**FACTS, "geo": {"lat": 34.7, "lng": 135.5}}, False)):
            seller, _ = states.seller("架空亭")
            seller[0].search.side_effect = lambda query: [{"name": "架空亭", "url": "https://seller.example/0", "geo": PIN}]
            main = Mock(spec=["search", "detail"])
            main.detail.side_effect = refused(429)
            args = Namespace(url="https://tabelog.com/x", place={"name": "架空亭", **facts}, **WHEN)
            providers = {"tabelog": (main, None), "seller": seller}
            if matched:
                found = compare_booking(args, providers=providers)
                self.assertEqual(found["identity"], {"confirmed": True, "source": "earlier_read"})
                self.assertEqual(found["available_providers"], ["seller"])
            else:
                with self.assertRaises(OSError):
                    compare_booking(args, providers=providers)

    def test_a_watch_remembers_which_restaurant_it_is(self):
        with TemporaryDirectory() as tmp:
            base = dict(file=str(Path(tmp) / "w.json"), index=None, plan=None, note=None, provider=None, also="all")
            entry = dict(name="架空亭", url="u", **WHEN)
            waitlist(Namespace(wait_cmd="add", **base, **entry), check_availability=None)
            answers = {"providers": {}, "identity": {"confirmed": True}, "venue": {"name": "架空亭", **FACTS, "offers": []}}
            waitlist(Namespace(wait_cmd="check", **base, **entry), check_availability=None, check_also=lambda *_: answers)
            saved = json.loads(Path(base["file"]).read_text(encoding="utf-8"))["waitlist"][0]["place"]
        self.assertEqual(saved, {"name": "架空亭", **FACTS})
