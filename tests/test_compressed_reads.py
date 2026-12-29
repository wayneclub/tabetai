"""Both transfer size and expanded size remain bounded."""
import gzip
from unittest import TestCase
from unittest.mock import patch
from urllib.request import Request

from tabetai.providers.transport.reading import reader, send


class CompressedReadTest(TestCase):
    def test_identity_gzip_and_limits(self):
        with patch("tabetai.providers.transport.reading.paced.urlopen") as connection:
            reply = connection.return_value.__enter__.return_value
            request = Request("https://example.org/")
            fetch = reader("demo", 64, compressed=True)

            def read(body, encoding="gzip"):
                reply.headers = {"Content-Encoding": encoding}
                reply.read.return_value = body[:65]
                return send(request, 1, fetch, "demo", 64)

            self.assertEqual(read(gzip.compress(b"a"*64)), b"a"*64)
            self.assertEqual(request.get_header("Accept-encoding"), "gzip")
            self.assertEqual(read(b"plain", "identity"), b"plain")
            for body in (gzip.compress(b"a"*65), b"x"*65):
                with self.assertRaises(ValueError):
                    read(body)
            with self.assertRaises(gzip.BadGzipFile):
                read(b"broken")
