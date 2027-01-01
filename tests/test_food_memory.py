"""Dietary memory, post-visit feedback and consent-gated history."""
from datetime import date
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import food_fixtures as fx
from tabetai.application.food.memory import Feedback, History, Preferences, check_menu, taste, visit_key
from tabetai.domain import food_policy as policy
from tabetai.domain.signals import _ALLERGENS
from tabetai.domain.taste import Taste, derive_profile
from tabetai.localization.i18n import FOOD_I18N
from tabetai.providers.accounts import visits as history

TODAY = date(2026, 12, 22)
COOKIE = "session=fictional-cookie-value"
URL = "https://tabelog.com/demo/visits/"


def row(number, day, genre, status="来店済み", price="¥3,500"):
    return (f'<li><a href="https://tabelog.com/tokyo/A1301/A130101/1300000{number}/"><img></a>'
            f'<a href="https://tabelog.com/tokyo/A1301/A130101/1300000{number}/">架空店{number}</a>'
            f'<p>東京 / {genre}</p><p>{day} 19:00 2名 {price}</p><p>予約番号 SECRET{number}</p><p>{status}</p></li>')


PAGE = "<html><ul>" + row(1, "2026/11/01", "ラーメン") + row(2, "2026/10/01", "ラーメン") \
    + row(3, "2026/09/01", "寿司") + row(4, "2026/11/20", "焼肉", "キャンセル済み") + row(5, "2027/02/01", "焼肉") + "</ul></html>"


class MemoryCase(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def history(self):
        return History(self.dir / "consent.json", self.dir / "profile.json", today=TODAY, now=fx.NOW)

    def cli(self, *args, ok=True, **env):
        environ = {k: v for k, v in os.environ.items() if not k.startswith("TABETAI_")}
        out = subprocess.run([sys.executable, str(fx.ROOT / "tools/tabetai_cli.py"), *map(str, args)], text=True,
                             capture_output=True, env={**environ, "HOME": str(self.dir), **env})
        self.assertEqual(out.returncode == 0, ok, out.stdout + out.stderr)
        return json.loads(out.stdout), out


class PreferenceStoreTest(MemoryCase):
    def store(self, now=fx.NOW):
        return Preferences(self.dir / "p.json", now=now)

    def test_memory_is_private_applied_and_companions_stay_separate(self):
        self.store().record({"type": "allergy", "ingredient": "蝦", "id": "dietary:shrimp"})
        self.store().record({"type": "dislike", "ingredient": "羊肉", "id": "dietary:lamb"})
        self.store().record({"type": "allergy", "ingredient": "蕎麥", "person": "friend"})
        self.assertEqual(stat.S_IMODE((self.dir / "p.json").stat().st_mode), 0o600)
        shown = self.store().show()["apply_by_person"]
        self.assertEqual((shown["user"]["allergy"], shown["friend"]["allergy"]), (["shrimp"], ["buckwheat"]))
        self.assertEqual(len(self.store().constraints()), 2)
        self.assertEqual(len(self.store().constraints(("user", "friend"))), 3)

    def test_common_allergens_are_recognised_in_five_languages(self):
        for names, key in (("蝦 虾 えび 새우 shrimp", "shrimp"), ("蕎麥 荞麦 そば 메밀 buckwheat", "buckwheat"),
                           ("花生 花生 落花生 땅콩 peanuts", "peanut"), ("雞蛋 鸡蛋 卵 계란 eggs", "egg"),
                           ("海鮮 海鲜 魚介類 해산물 seafood", "seafood")):
            for name in names.split():
                self.assertEqual(policy.constraint("allergy", name, source="memory")["key"], key, name)
        for key in _ALLERGENS:
            self.assertEqual(set(FOOD_I18N[key]), set(fx.LANGS), key)
        menu = policy.check_text(policy.constraint("allergy", "蕎麥", source="memory"), "もりそば")
        self.assertEqual(menu["outcome"], "conflict")
        unknown = policy.check_text(policy.constraint("allergy", "奇異果", source="memory"), "季節の果物")
        self.assertEqual(unknown["reason"], "allergen_not_auto_detectable")

    def test_only_a_dislike_can_be_lifted_for_one_meal(self):
        self.store().record({"type": "allergy", "ingredient": "蝦"})
        self.store().record({"type": "dislike", "ingredient": "羊肉"})
        self.assertEqual([r["type"] for r in self.store().constraints(override=["羊肉"])], ["allergy"])
        self.assertEqual(len(self.store().constraints()), 2)
        with self.assertRaises(ValueError):
            self.store().constraints(override=["蝦"])

    def test_scopes_consent_correction_and_removal(self):
        with self.assertRaises(ValueError):
            self.store().record({"type": "dislike", "ingredient": "羊肉", "scope": "meal"})
        self.store().record({"type": "dislike", "ingredient": "羊肉", "scope": "meal", "expires_at": "2026-12-23T00:00:00Z"})
        self.assertEqual(self.store("2026-12-24T00:00:00Z").constraints(), [])
        lasting = fx.wish("body", "prefer", scope="persistent", expires_at=None)
        with self.assertRaises(ValueError):
            self.store().record(lasting)
        self.store().record(lasting, consent=True)
        self.store().record({**lasting, "id": "preference:2", "direction": "avoid"}, consent=True, replaces="preference:1")
        self.assertEqual([p["direction"] for p in self.store().show()["preferences"]], ["avoid"])
        self.store().remove("preference:2")
        self.assertEqual(self.store().show()["preferences"], [])

    def test_entries_a_host_saved_by_hand_still_apply(self):
        rows = [{"type": "allergy", "ingredient": "shrimp", "label_ja": "えび", "scope": "long_term", "person": "user",
                 "severity": "high", "stated_at": "2026-12-20", "confirmed_at": None, "status": "active"},
                {"type": "avoid", "ingredient": "lamb"}]
        for shape in (rows, {"entries": rows}):
            (self.dir / "p.json").write_text(json.dumps(shape))
            self.assertEqual({r["type"] for r in self.store().constraints()}, {"allergy", "dislike"})
        self.store().record({"type": "allergy", "ingredient": "蛋"})
        self.assertEqual(len(self.store().constraints()), 3)
        (self.dir / "p.json").write_text(json.dumps([{"type": "allergy"}]))
        with self.assertRaises(ValueError):  # never silently skipped
            self.store()

    def test_corrupt_file_is_never_overwritten(self):
        (self.dir / "p.json").write_text("{broken")
        with self.assertRaises(ValueError):
            self.store()
        self.assertEqual((self.dir / "p.json").read_text(), "{broken")

    def test_menu_recheck_blocks_hits_and_never_claims_safety(self):
        self.store().record({"type": "allergy", "ingredient": "蝦"})
        result = check_menu(self.store().constraints(), ["海老しんじょう", "季節の椀"])
        self.assertEqual([r["blocked"] for r in result["items"]], [True, False])
        self.assertIn("cross_contact", result["still_confirm"])
        self.assertIn("アレルギー", result["booking_note_ja"])
        self.assertNotIn('"safe"', json.dumps(result))


class FeedbackTest(MemoryCase):
    def booking(self, day, name="架空ラーメン", **changes):
        return {"name": name, "url": "https://tabelog.com/x/1/", "date": day, "time": "19:00", "people": 2,
                "status": "confirmed", **changes}

    def store(self):
        return Feedback(self.dir / "f.json", today=TODAY)

    def test_only_past_attended_visits_and_only_once(self):
        for changes in ({"status": "cancelled"}, {"status": "no_show"}):
            self.assertIsNone(self.store().eligible([self.booking("2026-12-21", **changes)])["visit"])
        for day in ("2026-12-22", "2026-12-25", "2026-11-01"):
            self.assertIsNone(self.store().eligible([self.booking(day)])["visit"], day)
        visit = self.store().eligible([self.booking("2026-12-21")], mark=True)["visit"]
        self.assertEqual((visit["cuisines"], visit["attendance"]), (["ramen"], "unknown"))
        self.assertIsNone(self.store().eligible([self.booking("2026-12-21")])["visit"])  # ignored: never retried

    def test_answered_signal_is_sampled_closed_and_removable(self):
        booking = self.booking("2026-12-20")
        saved = self.store().record({"visit_key": visit_key(booking), "overall": "liked", "cuisines": ["ramen"],
                                     "sensory": {"body": "too_high"}})
        self.assertIsNone(self.store().eligible([self.booking("2026-12-21")])["visit"])  # same signal
        self.assertIsNotNone(self.store().eligible([self.booking("2026-12-21", "架空寿司")])["visit"])
        self.store().remove(saved["saved"])
        self.assertIsNone(self.store().eligible([booking])["visit"])
        self.store().opt(True)
        self.assertEqual(self.store().eligible([self.booking("2026-12-21", "架空寿司")])["reason"], "opted_out")

    def test_unanswered_visits_carry_no_taste_and_untyped_values_fail(self):
        key = "a" * 24
        with self.assertRaises(ValueError):
            self.store().record({"visit_key": key, "outcome": "did_not_go", "overall": "disliked"})
        with self.assertRaises(ValueError):
            self.store().record({"visit_key": key, "sensory": {"yummy": "too_high"}})
        self.assertFalse((self.dir / "f.json").exists())

    def test_one_bad_night_is_a_small_weight(self):
        bad = {"outcome": "answered", "date": "2026-12-21", "overall": "disliked", "would_return": False,
               "cuisines": ["ramen"], "sensory": {"body": "too_high"}}
        points, reasons = Taste(None, [bad], TODAY).bonus(["ramen"])
        self.assertTrue(-2 < points < 0)
        self.assertEqual(reasons[0]["code"], "feedback_applied")
        self.assertGreaterEqual(Taste(None, [bad] * 50, TODAY).bonus(["ramen"])[0], -3)
        lighter = Taste(None, [bad], TODAY).bonus([], dims={"body": {"interval": [0, 1]}})[0]
        richer = Taste(None, [bad], TODAY).bonus([], dims={"body": {"interval": [4, 4]}})[0]
        self.assertGreater(lighter, richer)


class HistoryTest(MemoryCase):
    def fetch(self, pages=None, allowed=lambda: True, **options):
        calls = []
        def one(url, cookie):
            calls.append((url, cookie))
            page = (pages or {URL: PAGE})[url]
            if isinstance(page, Exception):
                raise page
            return page
        with patch.dict(os.environ, {"TABETAI_TABELOG_COOKIE": COOKIE}):
            result = history.fetch_history(url=URL, fetch=one, sleep=lambda _: None, allowed=allowed, **options)
        return result, calls

    def test_no_consent_means_nothing_is_read(self):
        for answer in (None, "no", "later", "revoke"):
            if answer:
                self.cli("history", "consent", "--answer", answer)
            for source in (("--html-file", self.dir / "missing.html"), ("--cookie-file", self.dir / "missing-cookie")):
                result, _ = self.cli("history", "fetch", *source, "--with-bookings", self.dir / "missing.json")
                self.assertEqual((result["status"], result["fetched"]), ("consent_required", False))
        self.assertFalse(self.cli("history", "status")[0]["may_offer"])

    def test_profile_keeps_shares_only_and_revoking_deletes_it(self):
        page = self.dir / "saved.html"
        page.write_text(PAGE)
        self.cli("history", "consent", "--answer", "yes")
        result, process = self.cli("history", "fetch", "--html-file", page, TABETAI_TABELOG_COOKIE=COOKIE)
        path = self.dir / "workspace/tabetai-taste-profile.json"
        self.assertEqual(result["profile"]["visits_analyzed"], 3)
        self.assertEqual((result["profile"]["skipped"]["cancelled"], result["profile"]["skipped"]["future"]), (1, 1))
        self.assertGreater(result["profile"]["cuisines"]["ramen"], result["profile"]["cuisines"]["sushi"])
        written = "".join(p.read_text() for p in self.dir.rglob("*.json")) + process.stdout + process.stderr
        for secret in ("架空店", "SECRET", "13000001", "2026-11-01", "2026/11/01", "3500", "fictional-cookie"):
            self.assertNotIn(secret, written)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.cli("food", "preference", "record", "--input", self.write({"type": "dislike", "ingredient": "羊肉"}))
        revoked, _ = self.cli("history", "consent", "--answer", "revoke")
        self.assertTrue(revoked["profile_deleted"])
        self.assertFalse(path.exists())
        self.assertEqual(len(self.cli("food", "preference", "show")[0]["dietary"]), 1)  # told directly: kept

    def write(self, value):
        path = self.dir / "input.json"
        path.write_text(json.dumps(value, ensure_ascii=False))
        return path

    def test_unverified_page_and_missing_session_are_reported(self):
        self.cli("history", "consent", "--answer", "yes")
        self.assertEqual(self.cli("history", "fetch")[0]["status"], "login_required")
        result, _ = self.cli("history", "fetch", "--url", URL)
        self.assertEqual((result["status"], result["login_required"]), ("login_required", True))
        self.assertFalse((self.dir / "workspace/tabetai-taste-profile.json").exists())

    def test_cookie_only_goes_to_a_read_only_tabelog_page(self):
        for url in ("http://tabelog.com/x/", "https://tabelog.com.evil.test/x/", "https://evil.test/", "https://u@tabelog.com/x/",
                    "https://tabelog.com/booking/cancel/", "https://tabelog.com:8443/x/", "https://tabelog.com/logout"):
            with self.assertRaises(ValueError, msg=url):
                history.validate_url(url)
        off_site = PAGE + '<a rel="next" href="https://evil.test/demo/visits/?p=2">'
        self.assertEqual(len(self.fetch({URL: off_site})[1]), 1)

    def test_paging_is_bounded_and_stops_on_denial(self):
        page = lambda n: PAGE + f'<a rel="next" href="/demo/visits/?p={n}">'
        pages = {URL: page(1), **{f"{URL}?p={n}": page(n + 1) for n in range(1, 30)}}
        self.assertEqual(len(self.fetch(pages, max_pages=99)[1]), history.MAX_PAGES)
        pages[f"{URL}?p=1"] = history.HistoryUnavailable("provider_denied")
        (_, info), calls = self.fetch(pages)
        self.assertEqual((len(calls), info["stopped"]), (2, "provider_denied"))

    def test_revoking_mid_fetch_stops_and_writes_nothing(self):
        state = self.history()
        state.set_consent("granted")
        pages = {URL: PAGE + '<a rel="next" href="?p=2">', URL + "?p=2": PAGE}
        answers = iter([True, False])
        with self.assertRaises(history.HistoryUnavailable) as caught:
            self.fetch(pages, allowed=lambda: next(answers))
        self.assertEqual(caught.exception.code, "consent_revoked")
        state.set_consent("revoked")
        self.assertEqual(state.analyze(history.parse_history(PAGE), {})["status"], "consent_required")
        self.assertFalse(state.profile_path.exists())

    def test_legacy_saved_html_shares_profile_and_respects_withdrawal(self):
        page = self.dir / "visits.html"
        page.write_text(PAGE)
        result, _ = self.cli("history", "--consent", "--save-profile", "--html-file", page)
        self.assertTrue(result["profile_saved"])
        shown, _ = self.cli("history", "show")
        self.assertEqual(shown["consent"], "granted")
        self.assertNotIn("架空", json.dumps(shown, ensure_ascii=False))
        self.assertTrue(shown["profile"]["visits_analyzed"])
        self.cli("history", "--revoke")
        denied, _ = self.cli("history", "--consent", "--html-file", self.dir / "missing")
        self.assertFalse(denied["fetched"])

    def test_reading_without_consent_preserves_legacy_aggregate(self):
        state = self.history()
        state.profile_path.write_text('{"consent":true,"taste_profile":{}}')
        self.assertIsNone(state.profile())
        self.assertTrue(state.profile_path.exists())

    def test_profile_without_consent_is_not_used(self):
        state = self.history()
        state.set_consent("granted")
        state.analyze(history.parse_history(PAGE), {})
        self.assertIsNotNone(taste(state, Feedback(self.dir / "f.json", today=TODAY)))
        (self.dir / "consent.json").unlink()
        self.assertIsNone(taste(state, Feedback(self.dir / "f.json", today=TODAY)))
        self.assertFalse(state.profile_path.exists())

    def test_correction_survives_reanalysis_and_old_profiles_fade(self):
        state = self.history()
        state.set_consent("granted")
        state.analyze(history.parse_history(PAGE), {})
        state.exclude("ramen")
        profile = state.analyze(history.parse_history(PAGE), {})["profile"]
        self.assertNotIn("ramen", profile["cuisines"])
        fresh = derive_profile(history.parse_history(PAGE), TODAY)
        now = Taste(fresh, [], TODAY).bonus(["ramen"])[0]
        later = Taste(fresh, [], date(2028, 12, 22)).bonus(["ramen"])[0]
        self.assertTrue(0 < later < now <= 5)

    def test_a_booking_without_a_visit_mark_does_not_count(self):
        page = "<ul>" + row(1, "2026/11/01", "ラーメン", "") + row(2, "2026/10/01", "寿司") + "</ul>"
        profile = derive_profile(history.parse_page(page), TODAY)
        self.assertEqual((profile["visits_analyzed"], profile["skipped"]["not_confirmed"]), (1, 1))
        self.assertEqual(derive_profile(history.parse_page(page, True), TODAY)["visits_analyzed"], 2)

    def test_first_release_profile_is_replaced_not_fatal(self):
        state = self.history()
        state.set_consent("granted")
        state.profile_path.write_text('{"consent": true, "taste_profile": {"visits_analyzed": 2}}')
        self.assertIsNone(state.profile())
        self.assertEqual(state.status()["personalization"], "current_information_only")
        self.assertEqual(state.analyze(history.parse_page(PAGE), {})["status"], "ok")
        self.assertEqual(state.profile()["schema_version"], 2)

    def test_history_link_comes_from_the_points_page(self):
        link = '<a href="/setting/reservation/history/">予約履歴</a>'
        found = "https://tabelog.com/setting/reservation/history/"
        pages, calls = {history.POINTS_URL: link, found: PAGE}, []
        def one(url, cookie):
            calls.append(url)
            return pages[url]
        options = {"fetch": one, "sleep": lambda _: None}
        with patch.dict(os.environ, {"TABETAI_TABELOG_COOKIE": COOKIE}):
            self.assertEqual(len(history.fetch_history(**options)[0]), 5)
            self.assertEqual(calls, [history.POINTS_URL, found])
            for page in ("<p>none</p>", '<a href="https://evil.test/">予約履歴</a>'):
                pages[history.POINTS_URL] = page
                with self.assertRaises(history.HistoryUnavailable) as caught:
                    history.fetch_history(**options)
                self.assertEqual(caught.exception.code, "history_link_not_found")

    def test_login_page_is_not_read_as_empty_history(self):
        with self.assertRaises(history.HistoryUnavailable) as caught:
            self.fetch({URL: '<a href="/account/login">login</a>'})
        self.assertEqual(caught.exception.code, "login_required")


class CommandTest(MemoryCase):
    def test_offline_flow_applies_memory_and_writes_private_output(self):
        corpus = fx.corpus(self.dir)
        write = lambda name, value: (self.dir / name).write_text(json.dumps(value, ensure_ascii=False)) and self.dir / name
        self.cli("food", "preference", "record", "--input", write("d.json", {"type": "allergy", "ingredient": "胡麻"}))
        ctx = write("c.json", fx.context(destination_id="place:demo"))
        base = ("--corpus", corpus, "--as-of", fx.NOW, "--context", ctx)
        found, _ = self.cli("food", "retrieve", *base)
        self.assertIn("requires_confirmation", json.dumps(found["items"]))
        out = self.dir / "plan.json"
        self.cli("food", "plan", *base, "--directions", write("dir.json", [fx.direction()]), "--area", "Ginza", "--out", out)
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
        self.assertEqual(len(json.loads(out.read_text())["queries"]), 1)

    def test_local_topics_are_opt_in_and_reproducible(self):
        from tabetai.commands.food import _index
        from argparse import Namespace
        options = Namespace(corpus=None, allow_draft=True)
        with patch.dict(os.environ, {"TABETAI_FOOD_CORPUS": ""}):
            first = _index(options, "2026-12-23T12:00:00Z")
            later = _index(options, "2026-12-24T10:00:00Z")
        self.assertEqual(first.digest, later.digest)
        self.assertEqual(first.status, "quarantine")
        self.assertEqual(first.resolve("抹茶")[0]["id"], "beverage:matcha")

    def test_errors_are_json_and_leave_recommend_available(self):
        # Ordinary name resolution now works offline in SQLite even if there
        # is no reviewed corpus. An explicit missing factual corpus still errors.
        found, _ = self.cli("food", "resolve", "--term", "x")
        self.assertEqual((found["matches"][0]["status"], found["matches"][0]["entity"]), ("not_found", None))
        result, _ = self.cli("food", "resolve", "--term", "x", "--corpus", self.dir / "missing", ok=False)
        self.assertEqual((result["error"], result["fallback"]), ("corpus_missing", "recommend"))


if __name__ == "__main__":
    unittest.main()
