"""Shared identity lookup and mobile photo budgets, without network access."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.providers import venue_index as index
from tabetai.application.host.media import inline_files


class CloudLookup(TestCase):
    def setUp(self):
        self.row = dict(name="見本 亭", area="銀座", provider="tabelog",
                        url="https://tabelog.com/tokyo/A0000/A000000/00000001/")
        self.response = MagicMock(status=200, headers={"Cache-Control":"private, no-store"})
        self.response.geturl.return_value = index.BASE + index.digest("見本 亭", "銀座")
        self.response.__enter__.return_value = self.response
        self.open = self.enterContext(patch.object(index, "urlopen", return_value=self.response))

    def reply(self, **changes):
        self.response.read.return_value = json.dumps(dict(schema=1, market="JP", venue=dict(self.row, **changes))).encode()

    def test_exact_only(self):
        self.reply()
        self.assertEqual(index.lookup("見本　亭", "銀座")["url"], self.row["url"])
        self.assertRegex(self.open.call_args.args[0].full_url, r"/JP/[a-f0-9]{64}$")
        for changes in [dict(name="見本"), dict(area="上野"), dict(url="https://example.test/")]:
            self.reply(**changes)
            self.assertIsNone(index.lookup("見本 亭", "銀座"))
        self.response.read.return_value = b"broken"
        self.assertIsNone(index.lookup("見本 亭", "銀座"))

    def test_default_hit_bypass_and_fallback(self):
        from tabetai.cli import main
        from tabetai.providers import registry
        from tabetai.application.search import by_name
        self.reply()
        args = ["search", "--area", "銀座", "--name", "見本 亭"]
        with patch.object(registry, "beside", return_value=({}, {})), patch.object(registry.Provider, "catalog"), \
                patch.object(by_name, "find", return_value={}) as live, redirect_stdout(StringIO()) as output:
            main(args)
            self.assertTrue(json.loads(output.getvalue())["identity_only"])
            live.assert_not_called()
            main(args + ["--live"])
            main(args + ["--people", "2"])
            self.open.assert_called_once()
            self.open.side_effect = TimeoutError()
            with patch("tabetai.providers.knowledge_index.urlopen", side_effect=TimeoutError):
                main(args)
            self.assertEqual(live.call_count, 3)

    def test_japan_v3_directory_after_legacy_miss(self):
        from tabetai.cli import main
        from tabetai.providers import knowledge_index
        url = "https://www.tablecheck.com/shops/demo/reserve"
        branch = {"branch": "JP/ginza/demo", "name": "Demo", "links": [{"provider": "tablecheck", "url": url}]}
        reply = MagicMock(status=200)
        reply.geturl.return_value = knowledge_index.BASE + "/v3/index/JP/ginza"
        reply.__enter__.return_value = reply
        reply.read.return_value = json.dumps({"schema": 3, "market": "JP", "area": "ginza", "branches": [branch]}).encode()
        self.open.side_effect = TimeoutError()
        with patch.object(knowledge_index, "urlopen", return_value=reply) as read, redirect_stdout(StringIO()) as output:
            main(["search", "--area", "銀座", "--name", "Demo"])
            self.assertEqual(json.loads(output.getvalue())["places"][0]["branch_id"], branch["branch"])
            self.assertEqual(read.call_args.args[0].full_url, reply.geturl.return_value)

    def test_photo_budgets(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "card.html"
            from io import BytesIO
            from PIL import Image
            photo = BytesIO()
            Image.new("RGB", (320, 180)).save(photo, "JPEG")
            for count in (0, 1, 5):
                path.write_text("".join(f'<img src="https://tblg.k-img.com/640x640_rect_{i}">' for i in range(5)))
                fetch = MagicMock(return_value=photo.getvalue())
                inline_files(Path(tmp), [path], fetch_image=fetch, photos=count)
                self.assertEqual(fetch.call_count, count)
                self.assertEqual(path.read_text().count("data:image/"), count)
                if count == 1:
                    self.assertIn("320x320", fetch.call_args.args[0])

    def test_no_reuse_of_legacy_cached_response(self):
        self.reply()
        self.response.headers = {"Cache-Control": "public, max-age=3600"}
        self.assertIsNone(index.lookup("見本 亭", "銀座"))
