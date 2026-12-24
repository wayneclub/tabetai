import argparse
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.providers.adapters import tabelog


class ProviderDetailTest(unittest.TestCase):
    def test_detail_command_resolves_booking_flag_from_public_page(self):
        html = '''
        <script type="application/ld+json">{"@type":"Restaurant","name":"Fixture Sukiyaki"}</script>
        <table><tr><th>Address</th><td>Osaka</td></tr>
        <tr><th>Reservations</th><td>予約可能</td></tr></table>
        '''
        url = "https://tabelog.com/en/osaka/A2701/A270107/12345678/"
        with patch.object(tabelog, "fetch", return_value=html) as fetch:
            row = tabelog.detail(argparse.Namespace(url=url, locale="en"))
        fetch.assert_called_once_with(url, "en")
        self.assertEqual(row["name"], "Fixture Sukiyaki")
        self.assertEqual(row["address"], "Osaka")
        self.assertIsNone(row["online_booking"])  # it may take them by phone only
        with patch.object(tabelog, "fetch", return_value=html + '<a class="js-show-yoyaku-modal">'):
            row = tabelog.detail(argparse.Namespace(url=url, locale="en"))
        self.assertIs(row["online_booking"], True)
