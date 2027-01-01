import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tabetai.application.update_check import (
    ASK_DISABLE, LATER, NOTICE, NOTICE_TAIL, OPTION, PROACTIVE, SMALL_NOTICE,
    check_update, fetch_latest, notice_html, parse_highlights, parse_summaries,
    parse_version, proactive_status, record_announcement, record_later, select_highlights,
    set_proactive,
)

DAY = 24 * 3600
ROOT = Path(__file__).resolve().parents[1]
SUMMARIES = {"zh-TW": "新增韓國支援。", "en": "Adds Korea support."}


def release(version="v1.1.0", summaries=None, **extra):
    return {"version": version,
            "summaries": SUMMARIES if summaries is None else summaries, **extra}


class UpdateCheckTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.version = root / "VERSION"
        self.state = root / "state.json"
        self.fetches = 0

    def tearDown(self):
        self.dir.cleanup()

    def fetch(self, result):
        def run():
            self.fetches += 1
            return result
        return run

    def check(self, now, result=None, lang="zh-TW"):
        if result is None:
            result = release()
        return check_update(lang, now=now, fetch=self.fetch(result),
                            version_file=self.version, state_file=self.state)

    def test_newer_release_reminds_with_version_summary_and_option(self):
        self.version.write_text("1.0.0")
        result = self.check(now=1_000_000)
        self.assertTrue(result["update_available"])
        self.assertTrue(result["remind"])
        self.assertEqual(result["current"], "v1.0.0")
        self.assertEqual(result["latest"], "v1.1.0")
        self.assertIn("v1.1.0", result["notice"])
        self.assertIn("新增韓國支援", result["notice"])
        self.assertIn("批准", result["option"])
        self.assertIn("INSTALL.md", result["option"])
        self.assertIn("要現在更新嗎", result["notice"])
        self.assertEqual(result["later_option"], LATER["zh-TW"])

    def test_same_or_older_release_never_reminds(self):
        self.version.write_text("1.1.0")
        self.assertFalse(self.check(now=1_000_000)["remind"])
        self.version.write_text("2.0.0")
        result = self.check(now=1_000_000 + DAY + 1)
        self.assertFalse(result["update_available"])
        self.assertFalse(result["remind"])

    def later(self, now):
        return record_later("zh-TW", now=now, version_file=self.version,
                            state_file=self.state)

    def test_a_new_version_is_never_hidden_by_an_older_cooldown(self):
        # The v1.3.0 bug: reminded about one version, the next release a
        # day later was silenced by that version's global cooldown.
        self.version.write_text("1.0.0")
        self.assertTrue(self.check(now=1_000_000, result=release("v1.1.0"))["remind"])
        result = self.check(now=1_000_000 + DAY + 1, result=release("v1.2.0"))
        self.assertTrue(result["remind"])
        self.assertIn("v1.2.0", result["notice"])

    def test_legacy_global_cooldown_does_not_hide_a_new_version(self):
        # State written by the old logic: last_reminded, no version on it.
        self.version.write_text("1.2.0")
        self.state.write_text('{"last_reminded": 1000000}')
        result = self.check(now=1_000_000 + 3600, result=release("v1.3.0"))
        self.assertTrue(result["remind"])

    def test_asked_once_then_only_the_small_line(self):
        self.version.write_text("1.0.0")
        self.assertTrue(self.check(now=1_000_000)["remind"])
        result = self.check(now=1_000_000 + DAY + 1)
        self.assertFalse(result["remind"])
        self.assertTrue(result["small_notice"])
        self.assertIn("v1.1.0", result["small_notice_text"])
        self.assertIsNone(result["option"])

    def test_later_snoozes_three_days_then_asks_once_more(self):
        self.version.write_text("1.0.0")
        self.assertTrue(self.check(now=1_000_000)["remind"])
        recorded = self.later(now=1_000_000)
        self.assertEqual((recorded["declines"], recorded["muted"]), (1, False))
        result = self.check(now=1_000_000 + DAY + 1)
        self.assertFalse(result["remind"])
        self.assertTrue(result["small_notice"])
        self.assertTrue(self.check(now=1_000_000 + 3 * DAY + 1)["remind"])

    def test_unknown_version_second_ask_waits_a_week(self):
        # Pre-semver installs carry a commit SHA (or nothing) in VERSION.
        self.version.write_text("a" * 40)
        self.assertTrue(self.check(now=1_000_000)["remind"])
        self.later(now=1_000_000)
        self.assertFalse(self.check(now=1_000_000 + 3 * DAY + 1)["remind"])
        self.assertTrue(self.check(now=1_000_000 + 7 * DAY + 1)["remind"])

    def test_duplicate_later_and_ignored_reask_do_not_repeat_notification(self):
        self.version.write_text("1.0.0")
        self.check(now=1_000_000)
        first = self.later(now=1_000_001)
        second = self.later(now=1_000_002)
        self.assertEqual((first["declines"], second["declines"], second["muted"]), (1, 1, False))
        when = 1_000_001 + 3 * DAY + 1
        self.assertTrue(self.check(now=when)["remind"])
        self.assertFalse(self.check(now=when + 1)["remind"])
        self.assertTrue(self.later(now=when + 2)["muted"])

    def test_hook_later_binds_the_announced_release_not_the_stale_cache(self):
        self.version.write_text("2.0.0")
        self.state.write_text(json.dumps({"latest": release("v1.3.0"), "proactive": "on", "last_check": 1_000_000,
                                         "check_ok": True}))
        self.assertFalse(record_later("en", version="v2.0.1", now=1_000_000,
                                      version_file=self.version, state_file=self.state)["recorded"])
        self.assertEqual(record_announcement("v2.0.1", now=1_000_000, version_file=self.version, state_file=self.state),
                         {"recorded": True, "notify": True})
        for invalid in ("v1.3.0", "v2.0.0", "v2.0.2"):
            self.assertFalse(record_later("en", version=invalid, now=1_000_000,
                                          version_file=self.version, state_file=self.state)["recorded"])
        declined = record_later("en", version="v2.0.1", now=1_000_000, version_file=self.version, state_file=self.state)
        self.assertEqual((declined["recorded"], declined["version"]), (True, "v2.0.1"))
        result = self.check(now=1_000_001, result=release("v2.0.1"))
        self.assertTrue(result["small_notice"])
        self.assertFalse(result["remind"])
        self.assertEqual(result["latest"], "v2.0.1")

    def test_a_delayed_later_cannot_decline_a_newer_release(self):
        self.version.write_text("1.0.0")
        self.check(now=1_000_000, result=release("v1.1.0"))
        self.check(now=1_000_000 + DAY + 1, result=release("v1.2.0"))
        before = self.state.read_bytes()
        self.assertFalse(record_later("en", version="v1.1.0", now=1_000_000 + DAY + 2,
                                      version_file=self.version, state_file=self.state)["recorded"])
        self.assertEqual(self.state.read_bytes(), before)

    def test_corrupt_cache_fields_keep_existing_opt_out_and_do_not_raise(self):
        self.version.write_text("1.0.0")
        self.state.write_text(json.dumps({"proactive": "off", "last_check": "invalid", "declines": [],
                                         "declined_versions": 42, "snooze_until": "invalid"}))
        result = self.check(now=1_000_000)
        self.assertTrue(result["remind"])
        self.assertFalse(result["proactive_notice"])
        self.assertEqual(proactive_status(state_file=self.state), {"proactive_notices": "off"})
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        self.assertEqual(record_announcement("v1.2.0", version_file=self.version, state_file=self.state),
                         {"recorded": True, "notify": False})

    def test_failed_later_save_reports_not_recorded(self):
        from unittest.mock import patch
        self.version.write_text("1.0.0")
        self.check(now=1_000_000)
        before = self.state.read_bytes()
        with patch("tabetai.application.update_check.save_json", side_effect=OSError("disk unavailable")):
            self.assertFalse(self.later(now=1_000_001)["recorded"])
        self.assertEqual(self.state.read_bytes(), before)

    def test_second_later_mutes_the_version_but_not_the_next(self):
        self.version.write_text("1.0.0")
        self.check(now=1_000_000)
        self.later(now=1_000_000)
        self.check(now=1_000_000 + 3 * DAY + 1)
        recorded = self.later(now=1_000_000 + 3 * DAY + 1)
        self.assertTrue(recorded["muted"])
        result = self.check(now=1_000_000 + 30 * DAY)
        self.assertFalse(result["remind"])
        self.assertFalse(result["small_notice"])
        self.assertTrue(result["muted"])
        result = self.check(now=1_000_000 + 31 * DAY, result=release("v1.2.0"))
        self.assertTrue(result["remind"])

    def decline_twice(self, version, start):
        self.check(now=start, result=release(version))
        self.later(now=start)
        self.check(now=start + 3 * DAY + 1, result=release(version))
        return self.later(now=start + 3 * DAY + 1)

    def test_declining_two_versions_asks_once_about_stopping(self):
        self.version.write_text("1.0.0")
        first = self.decline_twice("v1.1.0", 1_000_000)
        self.assertFalse(first["ask_disable"])
        second = self.decline_twice("v1.2.0", 1_000_000 + 10 * DAY)
        self.assertTrue(second["ask_disable"])
        self.assertEqual(second["ask_disable_text"], ASK_DISABLE["zh-TW"])
        self.assertTrue(second["keep_option"] and second["stop_option"])
        # Answering settles it: a third declined version never re-asks.
        set_proactive(True, state_file=self.state)
        third = self.decline_twice("v1.3.0", 1_000_000 + 20 * DAY)
        self.assertFalse(third["ask_disable"])

    def test_updating_clears_the_decline_record(self):
        self.version.write_text("1.0.0")
        self.decline_twice("v1.1.0", 1_000_000)
        self.version.write_text("1.1.0")
        self.assertFalse(self.check(now=1_000_000 + 10 * DAY)["update_available"])
        # A later streak starts from scratch, so one declined version
        # after updating does not raise the ask-once question.
        recorded = self.decline_twice("v1.2.0", 1_000_000 + 20 * DAY)
        self.assertFalse(recorded["ask_disable"])

    def test_highlights_fixed_first_at_most_three_with_a_new_slot(self):
        self.version.write_text("1.0.0")
        result = self.check(now=1_000_000, result=release(
            fixed={"zh-TW": ["牛肉麵更準", "不會再失敗", "第三件"]},
            new={"zh-TW": ["小卡顯示平均消費"]},
            url="https://example.invalid/releases/v1.1.0"))
        self.assertEqual([h["kind"] for h in result["highlights"]],
                         ["fixed", "fixed", "new"])
        self.assertIn("修好了：牛肉麵更準", result["notice"])
        self.assertIn("新功能：小卡顯示平均消費", result["notice"])
        self.assertNotIn("第三件", result["notice"])
        self.assertIn("看全部更新：https://example.invalid/releases/v1.1.0",
                      result["notice"])

    def test_old_release_falls_back_to_summary_clauses(self):
        highlights = select_highlights(
            {"summaries": {"zh-TW": "搜尋更準；不會再失敗；小卡更完整；第四件"}},
            "zh-TW")
        self.assertEqual(len(highlights), 3)
        self.assertEqual(highlights[0]["text"], "搜尋更準")

    def test_parse_highlights_and_importance(self):
        body = ("Fixed (zh-TW): 甲；乙\nNew (en): One; Two\n"
                "Importance: important\nSummary (en): text\n")
        parsed = parse_highlights(body)
        self.assertEqual(parsed["fixed"], {"zh-TW": ["甲", "乙"]})
        self.assertEqual(parsed["new"], {"en": ["One", "Two"]})
        self.assertEqual(parsed["importance"], "important")
        self.assertEqual(parse_highlights("Summary (en): text"),
                         {"fixed": {}, "new": {}, "importance": None})

    def test_important_and_far_behind_wording(self):
        self.version.write_text("1.0.0")
        result = self.check(now=1_000_000, result=release(importance="important"))
        self.assertTrue(result["urgent"])
        self.assertIn("重要的修正", result["notice"])
        result = self.check(now=1_000_000 + DAY + 1, result=release("v1.3.0"))
        self.assertTrue(result["urgent"])
        self.assertEqual(result["behind_minors"], 3)
        self.assertIn("落後好幾個版本", result["notice"])

    def test_failed_check_is_silent_and_retries_later(self):
        self.version.write_text("1.0.0")
        result = check_update("zh-TW", now=1_000_000, fetch=self.fetch(None),
                              version_file=self.version, state_file=self.state)
        self.assertFalse(result["update_available"])
        self.assertFalse(result["remind"])
        self.check(now=1_000_000 + 3600, result=None)
        self.assertEqual(self.fetches, 1)

    def test_fetch_exception_is_silent(self):
        def boom():
            raise OSError("network down")
        result = check_update("en", now=1_000_000, fetch=boom,
                              version_file=self.version, state_file=self.state)
        self.assertFalse(result["remind"])

    def test_all_languages_have_notice_and_option(self):
        for lang in ("zh-TW", "zh-CN", "en", "ja", "ko", "es"):
            self.assertIn("{version}", NOTICE[lang])
            self.assertIn("{version}", SMALL_NOTICE[lang])
            self.assertTrue(NOTICE_TAIL[lang])
            self.assertIn("INSTALL.md", OPTION[lang])
            self.assertTrue(LATER[lang])
            self.assertTrue(PROACTIVE[lang])
            html = notice_html(lang, "v1.1.0", "summary text")
            self.assertIn("v1.1.0", html)
            self.assertIn("summary text", html)
            small = notice_html(lang, "v1.1.0", small=True)
            self.assertIn("v1.1.0", small)
            self.assertLess(len(small), len(html))

    def test_parse_version_and_summaries(self):
        self.assertEqual(parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(parse_version("1.2.3\n"), (1, 2, 3))
        self.assertIsNone(parse_version("a" * 40))
        self.assertIsNone(parse_version("v1.2"))
        body = "Highlights\nSummary (zh-TW): 新增韓國支援。\nSummary (en): Adds Korea.\n"
        self.assertEqual(parse_summaries(body),
                         {"zh-TW": "新增韓國支援。", "en": "Adds Korea."})
        self.assertEqual(parse_summaries(None), {})


    def test_proactive_notice_until_choice_recorded(self):
        # Installs predating the default have no record: the reminder
        # carries the proactive line and flags the host to create the hook.
        self.version.write_text("1.0.0")
        result = self.check(now=1_000_000)
        self.assertTrue(result["proactive_notice"])
        self.assertIn(PROACTIVE["zh-TW"], result["notice"])
        set_proactive(True, state_file=self.state)
        self.assertEqual(proactive_status(state_file=self.state),
                         {"proactive_notices": "on"})
        result = self.check(now=1_000_000 + 3 * DAY + 1, result=release("v1.2.0"))
        self.assertTrue(result["remind"])
        self.assertFalse(result["proactive_notice"])
        self.assertNotIn(PROACTIVE["zh-TW"], result["notice"])

    def test_proactive_off_is_never_reasked(self):
        self.version.write_text("1.0.0")
        set_proactive(False, state_file=self.state)
        result = self.check(now=1_000_000)
        self.assertTrue(result["remind"])
        self.assertFalse(result["proactive_notice"])
        self.assertEqual(proactive_status(state_file=self.state),
                         {"proactive_notices": "off"})


    def test_a_choice_that_was_not_saved_is_not_confirmed(self):
        folder = Path(self.dir.name) / "a-file"
        folder.write_text("")
        self.assertEqual(set_proactive(False, state_file=folder / "state.json"), {"proactive_notices": None})

    def test_the_notice_shows_the_summary_as_text(self):
        self.assertIn("a &lt;b&gt; &amp; c", notice_html("en", "v1.1.0", "a <b> & c"))


class FetchLatestTest(unittest.TestCase):
    """The API carries the notes; its spent quota must not silence the check."""

    class Reply:
        def __init__(self, body=b"", url=""):
            self.body, self.url = body, url

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, _size=-1):
            return self.body

        def geturl(self):
            return self.url

    def send(self, api):
        def run(request, _timeout):
            if "api.github.com" in request.full_url:
                if api is None:
                    raise OSError("403 rate limit exceeded")
                return self.Reply(json.dumps(api).encode())
            return self.Reply(
                url="https://github.com/wayneclub/tabetai/releases/tag/v1.10.0")
        return run

    def test_api_answer_carries_the_notes(self):
        latest = fetch_latest(self.send({
            "tag_name": "v1.10.0",
            "body": "Summary (en): Faster installs.",
            "html_url": "https://github.com/wayneclub/tabetai/releases/tag/v1.10.0",
        }))
        self.assertEqual(latest["version"], "v1.10.0")
        self.assertEqual(latest["summaries"], {"en": "Faster installs."})

    def test_a_spent_api_quota_falls_back_to_the_redirect(self):
        latest = fetch_latest(self.send(None))
        self.assertEqual(latest["version"], "v1.10.0")
        self.assertEqual(latest["summaries"], {})
        self.assertTrue(latest["url"].endswith("/releases/tag/v1.10.0"))

    def test_both_reads_failing_is_silent(self):
        def run(_request, _timeout):
            raise OSError("offline")
        self.assertIsNone(fetch_latest(run))


class HookTest(unittest.TestCase):
    """Runs the hook with a host and a GitHub that this test plays."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.skill = self.home / "workspace/custom-skills/tabelog-booking"
        (self.home / "curl").write_text(
            "#!/bin/sh\n"
            "printf 'HTTP/2 302\\r\\nlocation: https://github.com/wayneclub/tabetai/releases/tag/v1.10.0\\r\\n\\r\\n'\n")
        (self.home / "curl").chmod(0o755)
        (self.home / "host.sh").write_text(
            "log() { :; }\nsilent() { echo silent; exit 0; }\nwake() { echo \"wake $2\"; exit 0; }\n")

    def poll(self, version=None, **env):
        if version is not None:
            self.skill.mkdir(parents=True, exist_ok=True)
            (self.skill / "VERSION").write_text(version)
        if self.skill.is_dir() and not (self.skill / "bin/tabelog.py").exists():
            (self.skill / "bin").mkdir(exist_ok=True)
            (self.skill / "bin/tabelog.py").write_text(
                f"import runpy; runpy.run_path({str(ROOT / 'tools/tabetai_cli.py')!r}, run_name='__main__')\n")
        return subprocess.run(
            ["bash", str(ROOT / "integrations/muse/hooks/tabetai-update-check.sh")], check=True, capture_output=True, text=True,
            env={**os.environ, "HOME": str(self.home), "PATH": f"{self.home}{os.pathsep}{os.environ['PATH']}",
                 "HATCH_HOOK_RUNTIME": str(self.home / "host.sh"), "HATCH_HOOK_STATE_DIR": str(self.home / "state"),
                 "TABETAI_UPDATE_HOUR": "10", "TABETAI_UPDATE_DAY": "2027-01-01", **env},
        ).stdout.strip()

    def test_a_newer_version_is_announced_once(self):
        self.assertIn("v1.10.0", self.poll("1.9.0", HATCH_HOOK_DRY_RUN="1"))  # a dry run does not count
        self.assertIn("v1.10.0", self.poll("1.9.0"))
        self.assertEqual(self.poll("1.9.0"), "silent")

    def test_the_latest_or_a_later_version_is_silent(self):
        self.assertEqual((self.poll("1.10.0"), self.poll("2.0.0")), ("silent", "silent"))

    def test_an_install_without_a_version_is_old(self):
        self.skill.mkdir(parents=True)
        self.assertIn("wake", self.poll())

    def test_night_never_wakes_and_the_morning_does(self):
        self.assertEqual(self.poll("1.9.0", TABETAI_UPDATE_HOUR="23"), "silent")
        self.assertEqual(self.poll("1.9.0", TABETAI_UPDATE_HOUR="8"), "silent")
        self.assertIn("v1.10.0", self.poll("1.9.0", TABETAI_UPDATE_HOUR="9"))
        # Already read today: later daytime polls stay silent, and the
        # next day the announced version is not announced again.
        self.assertEqual(self.poll("1.9.0", TABETAI_UPDATE_HOUR="20"), "silent")
        self.assertEqual(self.poll("1.9.0", TABETAI_UPDATE_DAY="2027-01-02"), "silent")

    def test_failed_network_poll_is_silent_and_retries_without_consuming_state(self):
        curl = self.home / "curl"
        valid = curl.read_text()
        curl.write_text("#!/bin/sh\nexit 28\n")
        self.assertEqual(self.poll("1.9.0"), "silent")
        self.assertFalse((self.home / "state").exists())
        curl.write_text(valid)
        self.assertIn("v1.10.0", self.poll("1.9.0"))

    def test_wrong_redirect_origin_is_not_an_observation(self):
        curl = self.home / "curl"
        curl.write_text(curl.read_text().replace("github.com/wayneclub/tabetai/", "example.invalid/"))
        self.assertEqual(self.poll("1.9.0"), "silent")
        self.assertFalse((self.home / "state").exists())

    def test_real_cli_later_handles_hook_only_announcement(self):
        self.assertIn("v1.10.0", self.poll("1.9.0"))
        self.assertTrue((self.home / "workspace/tabetai-update.json").is_file())
        command = [sys.executable, str(ROOT / "tools/tabetai_cli.py"), "update", "later", "--version", "v1.10.0", "--lang", "en"]
        result = subprocess.run(command, check=True, capture_output=True, text=True,
                                env={**os.environ, "HOME": str(self.home)})
        self.assertEqual(json.loads(result.stdout)["version"], "v1.10.0")

    def test_hook_honors_off_and_in_chat_reminder(self):
        self.skill.mkdir(parents=True)
        state = self.home / "workspace/tabetai-update.json"
        state.write_text(json.dumps({"proactive": "off"}))
        self.assertEqual(self.poll("1.9.0"), "silent")
        self.assertEqual(json.loads(state.read_text()), {"proactive": "off"})
        state.write_text(json.dumps({"reminded_version": "v1.10.0", "latest": release("v1.10.0")}))
        self.assertEqual(self.poll("1.9.0", TABETAI_UPDATE_DAY="2027-01-02"), "silent")

    def test_nothing_is_announced_after_tabi_was_removed(self):
        self.assertEqual(self.poll(), "silent")


class ReleaseAssetsTest(unittest.TestCase):
    def test_repo_version_changelog_and_hook_template(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertIsNotNone(parse_version(version))
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"[{version}]", changelog)
        hook = (ROOT / "integrations/muse/hooks/tabetai-update-check.sh").read_text(
            encoding="utf-8")
        self.assertIn("releases/latest", hook)
        self.assertIn("silent", hook)
        self.assertIn("wake", hook)
        install = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
        self.assertIn("Proactive update notices (on by default)", install)
        self.assertNotIn("opt-in", install)
        self.assertIn("hooks/tabetai-update-check.sh", install)
        # A failed update keeps the old version: backup before copying,
        # restore on failure, delete only after verification passes.
        self.assertIn("bak-update", install)
        self.assertIn("old version is still", install)
        self.assertIn("09:00", hook)


if __name__ == "__main__":
    unittest.main()
