"""Offline unit tests for RedNote social-note domain helpers."""

import unittest
from datetime import date

from tabetai.domain.social_notes import (
    as_review_excerpts,
    build_queries,
    card_links,
    clean_note_url,
    extract_note_id,
    is_relevant_note,
    note_score,
    parse_like_count,
    parse_note_date,
    select_notes,
)
from tabetai.localization.i18n import to_simplified
from tabetai.providers.clients.rednote import (
    discover_note_urls,
    extract_rednote_ids_from_html,
    fetch_and_select_notes,
    fetch_note,
    parse_note_html,
)


class TestRedNoteUrls(unittest.TestCase):
    def test_extract_and_clean_url_strips_tokens(self):
        raw = (
            "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e"
            "?xsec_token=abc&xsec_source=pc_search"
        )
        self.assertEqual(extract_note_id(raw), "6afbc2ba0000000022038a2e")
        self.assertEqual(
            clean_note_url(raw),
            "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e",
        )
        self.assertEqual(
            clean_note_url("https://www.rednote.com/zh/explore/6a456808000000000d00bc00"),
            "https://www.rednote.com/discovery/item/6a456808000000000d00bc00",
        )
        self.assertIsNone(clean_note_url("https://www.rednote.com/zh"))

    def test_build_queries_always_uses_simplified_chinese(self):
        q = build_queries("銀座 篝", "東京", aliases=("Ginza Kagari",), hashtags=("#東京拉麵",), simplify=to_simplified)
        self.assertEqual(q["keyword"], "东京 银座 篝")
        self.assertEqual(q["google_query"], "site:rednote.com 银座篝")
        self.assertGreaterEqual(len(q["google_search_urls"]), 3)
        self.assertTrue(any("Ginza Kagari" in item["query"] for item in q["google_search_urls"]))
        self.assertIn("tbs=qdr%3Ay", q["google_search_url"])
        self.assertIn("type=51", q["rednote_search_url"])
        tags = [item["tag"] for item in q["hashtag_urls"]]
        self.assertIn("银座篝", tags)
        self.assertIn("东京拉面", tags)
        self.assertTrue(all("type=54" in item["url"] for item in q["hashtag_urls"]))


class TestRedNoteParsing(unittest.TestCase):
    def test_parse_like_count(self):
        self.assertEqual(parse_like_count(62), 62)
        self.assertEqual(parse_like_count("1,234"), 1234)
        self.assertEqual(parse_like_count("2.4万"), 24000)
        self.assertEqual(parse_like_count("1.5萬"), 15000)
        self.assertEqual(parse_like_count("3.2k"), 3200)
        self.assertEqual(parse_like_count("-5"), 0)
        self.assertEqual(parse_like_count("赞"), 0)
        self.assertEqual(parse_like_count(None), 0)

    def test_parse_note_date(self):
        today = date(2026, 12, 29)
        self.assertEqual(parse_note_date("编辑于 2025-11-12", today=today), date(2025, 11, 12))
        self.assertEqual(parse_note_date("编辑于 11-16", today=today), date(2026, 11, 16))
        self.assertEqual(parse_note_date("7月1日", today=today), date(2026, 7, 1))
        self.assertEqual(parse_note_date("3天前", today=today), date(2026, 12, 26))
        self.assertEqual(parse_note_date("昨天", today=today), date(2026, 12, 28))
        self.assertEqual(parse_note_date(1794884282000, today=today), date(2026, 11, 17))
        self.assertEqual(parse_note_date("1794884282000", today=today), date(2026, 11, 17))
        self.assertIsNone(parse_note_date("2025-11", today=today))
        self.assertIsNone(parse_note_date("unknown", today=today))


class TestRedNoteSelection(unittest.TestCase):
    def test_filters_wrong_branches_and_grocery_posts(self):
        self.assertTrue(
            is_relevant_note(
                {"title": "东京| 銀座 篝 Ginza Kagari米其林拉面", "body": "松露鸡白汤很香"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )
        # Body mentions another branch for comparison, but title is clearly Ginza.
        self.assertTrue(
            is_relevant_note(
                {"title": "东京银座篝拉面体验", "body": "以前在大阪梅田也吃过"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )
        # Wrong branch in title -> rejected.
        self.assertFalse(
            is_relevant_note(
                {"title": "📍尖沙咀｜银座 篝·东京过江龙鸡白汤拉面", "body": "排队半小时"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )
        self.assertFalse(
            is_relevant_note(
                {"title": "🍜大阪梅田｜Ginza Kagari 篝", "body": "好吃"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )
        self.assertFalse(
            is_relevant_note(
                {"title": "「银座 篝」Ginza Kagari（成田机场店）", "body": "候机吃"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )
        self.assertFalse(
            is_relevant_note(
                {"title": "超市买回的「银座.篝」自己加工", "body": "泡面"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )

    def test_filters_meaningless_ads_questions_and_hashtag_spam(self):
        # Pure emoji / hashtag spam
        self.assertFalse(
            is_relevant_note(
                {"title": "银座篝", "body": "打卡😋 #东京拉面 #银座美食"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )
        # Reservation transfer / resale ad
        self.assertFalse(
            is_relevant_note(
                {"title": "出预约 银座篝", "body": "本周五两位，需要的私信"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )
        # Recruitment post
        self.assertFalse(
            is_relevant_note(
                {"title": "银座篝招人", "body": "招聘兼职服务员，时薪面议"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )
        # Short pure question (no visit feedback)
        self.assertFalse(
            is_relevant_note(
                {"title": "银座篝怎么预约", "body": "有人去过吗，值得去吗？"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )
        # Short but genuinely useful review is kept
        self.assertTrue(
            is_relevant_note(
                {"title": "银座篝拉面", "body": "松露鸡白汤很浓郁，排队一小时。"},
                name="銀座 篝",
                area="銀座",
                simplify=to_simplified,
            )
        )

    def test_recency_and_likes_ranking(self):
        today = date(2026, 12, 29)
        recent_good = {"likes": 300, "date": "2026-11-20"}
        very_old_viral = {"likes": 5000, "date": "2022-01-01"}
        self.assertGreater(
            note_score(recent_good, today=today),
            note_score(very_old_viral, today=today),
        )

    def test_select_notes_deduplicates_keeps_more_than_three_and_formats_reviews(self):
        today = date(2026, 12, 29)
        notes = [
            {
                "url": "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a21?xsec_token=abc",
                "title": "银座篝｜鸡白汤拉面",
                "body": "汤头浓郁",
                "date": "2026-11-16",
                "likes": "120",
            },
            # Duplicate id with richer body should replace the shorter record.
            {
                "url": "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a21",
                "title": "银座篝｜鸡白汤拉面",
                "body": "汤头浓郁，松露香气很足，晚上九点还在排队。",
                "date": "2026-11-16",
                "likes": "120",
            },
            {
                "url": "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a22",
                "title": "东京银座篝本店吐槽",
                "body": "排队太久，叉烧一般。",
                "date": "2026-10-05",
                "likes": "350",
            },
            {
                "url": "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a23",
                "title": "银座篝｜松露还是蛤蜊",
                "body": "推荐松露鸡白汤。",
                "date": "2026-12-01",
                "likes": "80",
            },
            {
                "url": "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a24",
                "title": "东京银座篝一人食",
                "body": "吧台空间小，但不影响口感。",
                "date": "2026-09-12",
                "likes": "210",
            },
            # Wrong branch: filtered out.
            {
                "url": "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a25",
                "title": "大阪梅田｜银座篝",
                "body": "好吃",
                "date": "2026-12-20",
                "likes": "900",
            },
        ]
        selected = select_notes(notes, name="銀座 篝", area="銀座", today=today, simplify=to_simplified)
        self.assertEqual(len(selected), 4)
        ids = [n["note_id"] for n in selected]
        self.assertNotIn("6afbc2ba0000000022038a25", ids)
        self.assertEqual(len(ids), len(set(ids)))

        dup = next(n for n in selected if n["note_id"] == "6afbc2ba0000000022038a21")
        self.assertIn("松露香气很足", dup["body"])
        self.assertNotIn("xsec_token", dup["url"])

        excerpts = as_review_excerpts(selected)
        self.assertEqual(len(excerpts), 4)
        self.assertEqual(excerpts[0]["source"], "rednote")
        self.assertTrue(excerpts[0]["url"].startswith("https://www.rednote.com/discovery/item/"))

    def test_prefers_last_six_months_pool_and_caps_card_links(self):
        today = date(2026, 12, 29)
        notes = [
            {
                "url": f"https://www.rednote.com/discovery/item/6afbc2ba0000000022038b{i:02x}",
                "title": f"东京银座篝拉面体验 {i}",
                "body": "鸡白汤浓郁",
                "date": "2026-10-15",
                "likes": 50 + i * 10,
            }
            for i in range(7)
        ] + [
            {
                "url": "https://www.rednote.com/discovery/item/6afbc2ba0000000022038cff",
                "title": "东京银座篝老文",
                "body": "两年前吃的",
                "date": "2024-05-01",
                "likes": 5000,
            }
        ]
        selected = select_notes(notes, name="銀座 篝", area="銀座", today=today, simplify=to_simplified)
        self.assertEqual(len(selected), 7)
        self.assertNotIn("6afbc2ba0000000022038cff", [n["note_id"] for n in selected])
        links = card_links(selected)
        self.assertEqual(len(links), 5)
        self.assertEqual(set(links[0].keys()), {"note_id", "url", "title", "date", "likes"})


class TestRedNoteHttpClient(unittest.TestCase):
    _SAMPLE_HTML = """
    <html><head><title>x</title></head><body>
    <script>window.__INITIAL_STATE__={
      "note": {
        "noteDetailMap": {
          "6afbc2ba0000000022038a2e": {
            "note": {
              "title": "东京| 銀座 篝 Ginza Kagari米其林拉面",
              "desc": "松露鸡白汤汤头很浓郁，晚上九点还在排队。",
              "time": 1794884282000,
              "lastUpdateTime": 1794884282000,
              "interactInfo": {
                "likedCount": "1.2k",
                "collectedCount": "99",
                "commentCount": "6",
                "shareCount": "138"
              },
              "tagList": [{"name": "东京拉面"}, {"name": "银座美食"}],
              "user": {"nickname": "测试食客"}
            }
          }
        }
      },
      "translate": {"originalCommentIds": new Set([]), "extra": undefined}
    };</script></body></html>
    """

    def test_parse_note_html_extracts_structured_fields(self):
        parsed = parse_note_html(
            self._SAMPLE_HTML,
            requested_url="https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e?xsec_token=abc",
            final_url="https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e?xsec_token=abc",
            today=date(2026, 12, 29),
        )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["note_id"], "6afbc2ba0000000022038a2e")
        self.assertEqual(parsed["url"], "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e")
        self.assertEqual(parsed["likes"], 1200)
        self.assertEqual(parsed["collects"], 99)
        self.assertEqual(parsed["comments"], 6)
        self.assertEqual(parsed["hashtags"], ["东京拉面", "银座美食"])
        self.assertEqual(parsed["date"], "2026-11-17")

    def test_parse_note_html_returns_none_on_404_or_login_redirect(self):
        self.assertIsNone(
            parse_note_html(
                self._SAMPLE_HTML,
                requested_url="https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e",
                final_url="https://www.rednote.com/404?source=/404/sec_abc",
            )
        )
        self.assertIsNone(
            parse_note_html(
                self._SAMPLE_HTML,
                requested_url="https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e",
                final_url="https://www.rednote.com/login?redirectPath=...",
            )
        )

    def test_fetch_note_keeps_xsec_token_for_fetch_and_cleans_output_url(self):
        seen = []

        def fake_fetch(url):
            seen.append(url)
            return 200, url, self._SAMPLE_HTML

        token_url = "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e?xsec_token=tok123"
        result = fetch_note(token_url, fetcher=fake_fetch, today=date(2026, 12, 29))
        self.assertEqual(seen, [token_url])
        self.assertEqual(result["url"], "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e")

    def test_a_link_with_a_token_is_read_only_from_rednote(self):
        from tabetai.providers.clients.rednote import _target_fetch_url

        path = "/explore/6afbc2ba0000000022038a2e?xsec_token=tok"
        for host in ("www.rednote.com", "rednote.com", "www.xiaohongshu.com"):
            self.assertEqual(_target_fetch_url(f"http://{host}{path}"), f"https://{host}{path}")
        for bad in ("example.com", "rednote.com.example.com", "notrednote.com", "www.rednote.com@example.com", "localhost:8080", "[bad"):
            self.assertEqual(_target_fetch_url(f"https://{bad}{path}"),
                             "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e")

    def test_fetch_and_select_notes_skips_404_and_ranks(self):
        def fake_fetch(url):
            if "000000000000000000000009" in url:
                return 200, "https://www.rednote.com/404?source=x", ""
            return 200, url, self._SAMPLE_HTML

        out = fetch_and_select_notes(
            [
                "https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e",
                "https://www.rednote.com/discovery/item/000000000000000000000009",
            ],
            name="銀座 篝",
            area="銀座",
            today=date(2026, 12, 29),
            fetcher=fake_fetch,
        )
        self.assertEqual(out["fetched"], 1)
        self.assertEqual(len(out["skipped"]), 1)
        self.assertEqual(len(out["selected"]), 1)

    def test_parse_note_html_preserves_word_undefined_and_cleans_tabs(self):
        html = """
        <script>window.__INITIAL_STATE__={
          "note": {"noteDetailMap": {"6afbc2ba0000000022038a2e": {"note": {
            "title": "Ginza Kagari",
            "desc": "An undefined flavor?\\t\\n\\n\\n\\nStill tasty.\\n#东京拉面[话题]#",
            "time": 1794884282000,
            "interactInfo": {"likedCount": "10"}
          }}}},
          "extra": undefined
        };</script>
        """
        parsed = parse_note_html(
            html,
            requested_url="https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e",
            today=date(2026, 12, 29),
        )
        self.assertIn("undefined flavor", parsed["body"])
        self.assertNotIn("\t", parsed["body"])
        self.assertNotIn("\n\n\n", parsed["body"])
        self.assertNotIn("[话题]", parsed["body"])
        self.assertIn("#东京拉面", parsed["body"])

    def test_parse_note_html_og_fallback_unescapes_entities(self):
        html = (
            '<meta property="og:title" content="Ramen &amp; Soba - rednote">'
            '<meta name="description" content="Chef&#39;s choice &quot;special&quot;">'
        )
        parsed = parse_note_html(
            html,
            requested_url="https://www.rednote.com/discovery/item/6afbc2ba0000000022038a2e",
        )
        self.assertEqual(parsed["title"], "Ramen & Soba")
        self.assertEqual(parsed["body"], 'Chef\'s choice "special"')

    def test_parse_note_html_og_fallback_rejects_generic_site_title(self):
        html = '<meta property="og:title" content="rednote (小红书) - global lifestyle hub">'
        self.assertIsNone(
            parse_note_html(
                html,
                requested_url="https://www.rednote.com/discovery/item/69fa9b35000000003503aa7d",
            )
        )

    def test_extract_and_discover_note_urls_from_search_html(self):
        sample = (
            '<a href="https://www.rednote.com/discovery/item/68dde30f00000000070229ae">a</a>'
            '<a href="https://www.rednote.com/zh/explore/694a38d4000000001e02ec06">b</a>'
            '<a href="https://www.rednote.com/discovery/item/68dde30f00000000070229ae">dup</a>'
        )
        self.assertEqual(
            extract_rednote_ids_from_html(sample),
            ["68dde30f00000000070229ae", "694a38d4000000001e02ec06"],
        )
        urls = discover_note_urls(
            ["site:rednote.com 银座篝"],
            fetcher=lambda _u: (200, _u, sample),
        )
        self.assertEqual(
            urls,
            [
                "https://www.rednote.com/discovery/item/68dde30f00000000070229ae",
                "https://www.rednote.com/discovery/item/694a38d4000000001e02ec06",
            ],
        )


class TestRedNoteCli(unittest.TestCase):
    def test_cli_queries_mode_outputs_simplified_urls(self):
        from tabetai.cli import _Commands
        from tabetai.commands.arguments import parse_args

        options = parse_args(["rednote-notes", "--name", "銀座 篝", "--area", "東京", "--queries"])
        self.assertEqual(options.cmd, "rednote-notes")
        result = _Commands()._rednote_notes(options)
        self.assertEqual(result["queries"]["keyword"], "东京 银座 篝")
        self.assertIn("site:rednote.com ", result["queries"]["google_query"])
        self.assertIn("type=51", result["queries"]["rednote_search_url"])
        self.assertTrue(any("type=54" in t["url"] for t in result["queries"]["hashtag_urls"]))

    def test_cli_rejects_malformed_json_on_stdin(self):
        import io
        from unittest.mock import patch
        from tabetai.cli import _Commands
        from tabetai.commands.arguments import parse_args

        options = parse_args(["rednote-notes", "--name", "銀座 篝", "--urls-stdin"])
        with patch("sys.stdin", io.StringIO("[not-valid-json")):
            with self.assertRaises(ValueError):
                _Commands()._rednote_notes(options)

    def test_cli_summary_batch_queries_and_missing_name_guard(self):
        import json
        import tempfile
        from pathlib import Path
        from tabetai.cli import _Commands
        from tabetai.commands.arguments import parse_args

        with self.assertRaises(ValueError):
            _Commands()._rednote_notes(parse_args(["rednote-notes"]))

        with tempfile.TemporaryDirectory() as tmp:
            summary_path = Path(tmp) / "recommend-summary.json"
            summary_path.write_text(
                json.dumps({
                    "query": {"area": "銀座"},
                    "restaurants": [
                        {"rank": 1, "name": "銀座 篝", "name_en": "Ginza Kagari", "name_ja": "銀座 篝"},
                        {"rank": 2, "name": "성수 곰탕", "name_en": "Seongsu Gomtang", "name_ko": "성수 곰탕", "name_zh": "聖水 牛骨湯"},
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            options = parse_args(["rednote-notes", "--summary", str(summary_path), "--queries"])
            result = _Commands()._rednote_notes(options)
            self.assertEqual(len(result["restaurants"]), 2)
            self.assertEqual(result["restaurants"][0]["rank"], 1)
            self.assertEqual(result["restaurants"][0]["queries"]["keyword"], "银座 篝")
            self.assertIn("site:rednote.com ", result["restaurants"][1]["queries"]["google_query"])
            ko_queries = [item["query"] for item in result["restaurants"][1]["queries"]["google_search_urls"]]
            self.assertTrue(any("Seongsu Gomtang" in q for q in ko_queries))
            self.assertTrue(any("圣水 牛骨汤" in q for q in ko_queries))


if __name__ == "__main__":
    unittest.main()
