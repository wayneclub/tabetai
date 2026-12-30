import json
import tempfile
import unittest
from argparse import Namespace
from contextlib import contextmanager
from pathlib import Path

from tabetai.application import stats


class StatsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.file = Path(self.dir.name) / "tabetai-stats.json"
        self.sent = []

    def tearDown(self):
        self.dir.cleanup()

    def sender(self, payload):
        self.sent.append(payload)
        return True

    def test_install_once_then_update_on_version_change(self):
        r = stats.report_if_needed("1.0.0", lang="zh-TW", device="ios", country="us",
                                   state_file=self.file, sender=self.sender)
        self.assertEqual(r, {"sent": True, "event": "install"})
        self.assertEqual(self.sent[0]["params"]["country"], "US")
        self.assertNotIn("ip", json.dumps(self.sent[0]).lower().replace("install", ""))
        r = stats.report_if_needed("1.0.0", state_file=self.file, sender=self.sender)
        self.assertFalse(r["sent"])
        r = stats.report_if_needed("1.1.0", state_file=self.file, sender=self.sender)
        self.assertEqual(r["event"], "update")
        self.assertEqual(self.sent[0]["client_id"], self.sent[1]["client_id"])

    def test_failure_retries_next_search(self):
        r = stats.report_if_needed("1.0.0", state_file=self.file, sender=lambda p: False)
        self.assertFalse(r["sent"])
        r = stats.report_if_needed("1.0.0", state_file=self.file, sender=self.sender)
        self.assertTrue(r["sent"])

    def test_one_event_goes_to_the_relay_and_counts_only_when_accepted(self):
        for status, accepted in ((200, True), (202, False)):
            with self.subTest(status):
                asked = []

                @contextmanager
                def send(request, timeout):
                    asked.append((request.full_url, request.get_method(), json.loads(request.data), timeout))
                    yield Namespace(status=status)

                self.assertEqual(stats.post({"event": "install"}, send), accepted)
                self.assertEqual(asked, [(stats.ENDPOINT, "POST", {"event": "install"}, 2)])

    def test_opt_out_never_sends(self):
        stats.set_enabled(False, self.file)
        r = stats.report_if_needed("1.0.0", state_file=self.file, sender=self.sender)
        self.assertFalse(r["sent"])
        self.assertEqual(self.sent, [])
        stats.set_enabled(True, self.file)
        self.assertTrue(stats.status(self.file)["stats_enabled"])

    def test_bad_values_become_unknown(self):
        stats.report_if_needed("1.0.0", lang="xx", device="watch", country="USA!",
                               install_source="ads", state_file=self.file, sender=self.sender)
        p = self.sent[0]["params"]
        self.assertEqual((p["lang"], p["device_type"], p["country"], p["install_source"]),
                         ("en", "unknown", "unknown", "unknown"))


if __name__ == "__main__":
    unittest.main()
