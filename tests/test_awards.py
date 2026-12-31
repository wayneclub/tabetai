"""Awards: what each platform publishes, what counts, and what the user sees."""

from argparse import Namespace
from unittest import TestCase

from tabetai.application.integration.records import card_data
from tabetai.domain.awards import champion, held, joined, labels, latest
from tabetai.domain.discovery_rank import UNRATED, reputation
from tabetai.domain.ranking import _score_parts
from tabetai.providers.adapters import tabelog, tablecheck

ARGS = Namespace(meal="lunch", time="12:00", budget=None, genre=None)


def badge(where, kind, name):
    return (f'<a class="{where}__target" href="#"><span class="c-badge-{kind} c-badge-{kind}--circle '
            f'c-badge-{kind}--{name}"><i>x</i></span></a>')


def points(honours, **row):
    return _score_parts({"honours": honours, **row}, ARGS, ctx={})["awards"]


class TabelogAwardTest(TestCase):
    def test_a_page_gives_the_medal_but_not_past_ones(self):
        page = (badge("rdheader-badge-award", "award", "2026silver")
                + badge("rdheader-badge-hyakumeiten", "hyakumeiten", "2025sushi")
                + badge("rstdtl-modal-award", "award", "2019gold"))
        self.assertEqual(labels(tabelog.page_honours(page)), ["Tabelog Award 2026 Silver", "Tabelog 百名店 2025"])

    def test_a_list_gives_each_place_its_own(self):
        def card(number, inside):
            return ('class="list-rst js-bookmark js-rst-cassette-wrap" data-detail-url="https://tabelog.com/tokyo/'
                    f'A1301/A130101/1300000{number}/"><a class="cpy-rst-name">店{number}</a>{inside}')

        rows = tabelog.parse_list(card(1, badge("list-rst__award", "award", "2026gold")) + card(2, ""))
        self.assertEqual([labels(r["honours"]) for r in rows], [["Tabelog Award 2026 Gold"], []])


class ShortListTest(TestCase):
    def test_places_that_drop_a_condition_are_not_results(self):
        def card(number):
            return ('class="list-rst js-bookmark js-rst-cassette-wrap" data-detail-url="https://tabelog.com/tokyo/'
                    f'A1301/A130101/1300000{number}/"><a class="cpy-rst-name">店{number}</a>')

        rows = tabelog.parse_list(card(1) + '<div class="list-alleviate-suggest">' + card(2) + card(3))
        self.assertEqual([r["name"] for r in rows], ["店1"])


class TableCheckAwardTest(TestCase):
    def row(self, *awards):
        fields = {"slug": "shop", "names": {"ja": "店"}, "awards": list(awards)}
        return tablecheck._normalize_search_v4_hit(fields, locale="tw", checked_at="2026-12-24T00:00:00Z")

    def test_michelin_and_tabelog_awards_are_read(self):
        row = self.row({"provider": "michelin", "award": "two_stars", "year": 2026},
                       {"provider": "tabelog", "award": "the_tabelog_award", "distinction": "bronze", "year": 2026},
                       {"provider": "tabelog", "award": "tabelog_top_100", "year": 2025},
                       {"provider": "someone", "award": "best_ever", "year": 2026})
        self.assertEqual(labels(row["honours"]),
                         ["Michelin ★★ 2026", "Tabelog Award 2026 Bronze", "Tabelog 百名店 2025"])
        self.assertIn("Michelin ★★ 2026", row["award"])

    def test_old_and_undated_awards_do_not_count(self):
        row = self.row({"provider": "tabelog", "award": "the_tabelog_award", "distinction": "gold", "year": 2018},
                       {"provider": "michelin", "award": "one_star"})
        self.assertEqual(row["honours"], [])
        self.assertNotIn("award", row)

    def test_a_place_without_the_field_is_unknown(self):
        row = tablecheck._normalize_search_v4_hit({"slug": "shop", "names": {"ja": "店"}}, locale="tw",
                                                  checked_at="2026-12-24T00:00:00Z")
        self.assertIsNone(row["honours"])


class AwardScoreTest(TestCase):
    def test_the_latest_edition_replaces_a_better_old_one(self):
        found = latest([("michelin", "two_stars", 2025), ("michelin", "one_star", 2026)], 2026)
        self.assertEqual(labels(found), ["Michelin ★ 2026"])

    def test_better_awards_count_more_and_unknown_is_neutral(self):
        def of(name):
            return latest([("tabelog_award", name, 2026)], 2026)

        steps = [points([]), points(None), points(latest([("hyakumeiten", None, 2026)], 2026)),
                 points(of("bronze")), points(of("silver")), points(of("gold"))]
        self.assertEqual(steps, sorted(set(steps)))
        self.assertEqual(steps[1], 0.5)

    def test_praise_and_chance_words_are_not_a_title(self):
        for text in ("日本料理の一つ", "日本酒を一杯", "全国から一流の食材", "世界一美味しい", "日本一の寿司", "日本全国の銘酒、一品料理",
                     "金賞受賞の日本酒", "the world's best cocktail", "大会の打ち上げで利用"):
            self.assertIsNone(champion(text), text)
        for text, scope in (("世界大会で優勝したバーテンダー", "world"), ("世界冠軍調酒師", "world"), ("World Champion 2019", "world"),
                            ("全国バーテンダー技能競技大会 総合優勝", "national"), ("全國調酒師冠軍", "national"),
                            ("カクテルコンテストで優勝", "competition"), ("からあげグランプリ金賞", "competition")):
            self.assertEqual((champion(text) or {}).get("name"), scope, text)

    def test_one_title_from_two_platforms_is_kept_once(self):
        title = champion("世界大会で優勝")
        self.assertEqual(joined([title], [title]), [title])

    def test_the_pill_names_the_medal_and_the_stars(self):
        from tabetai.presentation.muse.compare import _honour_pill
        found = latest([("tabelog_award", "gold", 2026), ("michelin", "two_stars", 2026)], 2026)
        pills = {_honour_pill(Namespace(lang="ja"), h, lambda text, *_: text) for h in found}
        self.assertEqual(pills, {"Tabelog Gold", "Michelin ★★"})

    def test_several_awards_count_once(self):
        gold = latest([("tabelog_award", "gold", 2026)], 2026)
        both = latest([("tabelog_award", "gold", 2026), ("hyakumeiten", None, 2026)], 2026)
        self.assertEqual(points(gold), points(both))

    def test_an_award_stands_in_only_for_a_missing_rating(self):
        star = latest([("michelin", "one_star", 2026)], 2026)
        rows = [dict(honours=star), dict(honours=[]), dict(honours=star, rating=3.5, reviews=50),
                dict(honours=[], rating=3.5, reviews=50)]
        reputation(rows, "a")
        quality = [r["reputation"]["quality"] for r in rows]
        self.assertGreater(quality[0], UNRATED)
        self.assertEqual(quality[1], UNRATED)
        self.assertEqual(quality[2], quality[3])  # its rating already says so

    def test_a_page_without_award_data_keeps_what_the_list_said(self):
        star = latest([("michelin", "one_star", 2026)], 2026)
        self.assertEqual(held({"honours": star}, {}), star)
        self.assertIsNone(held({}, {}))


class AwardDisplayTest(TestCase):
    def test_a_proven_match_adds_its_awards(self):
        mine = latest([("hyakumeiten", None, 2026)], 2026)
        theirs = latest([("michelin", "one_star", 2026), ("hyakumeiten", None, 2025)], 2026)
        row = {"provider": "tabelog", "name": "店", "url": "https://tabelog.com/1/", "honours": mine}
        other = {"provider": "tablecheck", "name": "店", "url": "https://www.tablecheck.com/shops/a", "honours": theirs}
        args = Namespace(date=None, time=None, people=2)
        _, info = card_data(row, {}, [other], args, "tabelog", [])
        self.assertEqual(labels(info["honours"]), ["Tabelog 百名店 2026"])
        _, info = card_data(row, {}, [dict(other, proven=True)], args, "tabelog", [])
        self.assertEqual(labels(info["honours"]), ["Michelin ★ 2026", "Tabelog 百名店 2026"])
