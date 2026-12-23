"""V-point balance lookup: parser + login-required behaviour (fictional data)."""
import argparse
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.providers.accounts.points import parse_points, points

PAGE = """
<html><body>
<div>保有Vポイント</div><div>1,250 pt</div>
<div>有効期限 2027年3月31日</div>
<div>食べログ限定Vポイント 300 pt</div>
<div>食べログ限定Vポイント有効期限 2027/6/28</div>
<table>
<tr><td>2026/12/01</td><td>ネット予約来店</td><td>+100 pt</td></tr>
<tr><td>2026/11/15</td><td>ネット予約利用</td><td>-500 pt</td></tr>
</table>
</body></html>
"""


class PointsTest(unittest.TestCase):
    def test_parse_balance_expiry_history(self):
        r = parse_points(PAGE)
        self.assertEqual(r["balance"], 1250)
        self.assertEqual(r["limited_balance"], 300)
        self.assertEqual(r["expiry"], "2027-03-31")
        self.assertEqual(r["limited_expiry"], "2027-06-28")
        self.assertEqual([h["points"] for h in r["history"]], [100, -500])

    def test_no_session_means_login_required_not_invented(self):
        old = os.environ.pop("TABETAI_TABELOG_COOKIE", None)
        try:
            r = points(argparse.Namespace(cookie_file=None, html_file=None))
        finally:
            if old is not None:
                os.environ["TABETAI_TABELOG_COOKIE"] = old
        self.assertTrue(r["login_required"])
        self.assertIsNone(r["balance"])

    def test_unknown_layout_warns(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
            f.write("<html><body>保有Vポイント</body></html>")
            name = f.name
        r = points(argparse.Namespace(cookie_file=None, html_file=name))
        self.assertIsNone(r["balance"])
        self.assertIn("parse_warning", r)


if __name__ == "__main__":
    unittest.main()
