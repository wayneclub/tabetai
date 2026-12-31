"""A refused provider stops at once, pauses across commands, and says so. Offline."""
import argparse
from email.message import Message
import gzip
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tabetai import cli
from tabetai.providers.transport.errors import status_error
from tabetai.providers.transport import browser_http, host_turn, web
from tabetai.providers.adapters import hotpepper, tablecheck
from tabetai.providers.transport.cooldown import Cooldown, refusal

HOTPEPPER = "https://www.hotpepper.jp/strJ000000001/"
IKYU = "https://restaurant.ikyu.com/100001/"
WHEN = ["--date", "2099-01-14", "--time", "19:00"]
SHOP = "<html><h1>Fixture Shop</h1></html>"


class Offline(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.requests = []
        for item in (patch.dict("os.environ", {"TABETAI_CACHE_DIR": tmp.name}),
                     patch.object(host_turn, "DEFAULT_INTERVAL_S", 0)):
            item.start()
            self.addCleanup(item.stop)

    def command(self, *argv):
        """Run one command as a new process would: no memory of the last one."""
        web._BLOCKED.clear()
        web._PAGES.clear()
        self.requests.clear()
        out = io.StringIO()
        with patch.object(sys, "argv", ["tabetai", *argv]), patch("sys.stdout", out):
            try:
                cli.main()
            except SystemExit:
                pass
        return json.loads(out.getvalue())


class FakeReply(io.BytesIO):
    def __init__(self, body, headers):
        super().__init__(body)
        self.headers, self.status = headers, 200


class PlainHotPepperTest(Offline):
    def test_every_page_is_read_without_a_browser(self):
        sent = []
        page = '<script type="application/ld+json">{"@type": "Restaurant", "name": "Fixture Shop"}</script>'

        def plain(request, timeout):
            sent.append(request)
            headers = Message()
            headers["Content-Encoding"] = "gzip"
            return FakeReply(gzip.compress(page.encode()), headers)

        with patch("urllib.request.urlopen", side_effect=plain), \
                patch.object(browser_http, "get_session", side_effect=AssertionError("used a browser")), \
                patch.object(browser_http, "_get_curl_session", side_effect=AssertionError("imitated a browser")):
            self.assertEqual(self.command("detail", "--url", HOTPEPPER)["name"], "Fixture Shop")
            self.command("booking-check", "--url", HOTPEPPER, *WHEN)
        calendar = next(r for r in sent if "ajaxCalendar" in r.full_url)
        self.assertEqual(calendar.get_header("Referer"), HOTPEPPER + "yoyaku/")
        for request in sent:
            agent = request.get_header("User-agent")
            self.assertIn("restaurant-lookup/1.0", agent)
            self.assertFalse(any(word in agent for word in ("Chrome", "tabetai")), agent)


class CurlRefusalTest(Offline):
    def answer(self, reply):
        test = self

        class Session:
            def get(self, url, **_):
                test.requests.append(url)
                status, text = reply(url)
                return argparse.Namespace(status_code=status, text=text, headers={"Retry-After": "90"})

            def request(self, method, url, **_):
                return self.get(url)

        def plain(request, timeout):
            answer = Session().get(request.full_url)
            headers = Message()
            headers["Retry-After"] = "90"
            if answer.status_code >= 400:
                raise status_error(request.full_url, answer.status_code, "", headers)
            return FakeReply(answer.text.encode(), headers)

        for item in (patch.object(browser_http, "_get_curl_session", return_value=Session()),
                     patch("urllib.request.urlopen", side_effect=plain)):
            item.start()
            self.addCleanup(item.stop)

    def test_a_limit_pauses_the_next_command_too(self):
        self.answer(lambda url: (429, ""))
        for name, url in (("hotpepper", HOTPEPPER), ("ikyu", IKYU)):
            first = self.command("detail", "--url", url)
            self.assertEqual((first["provider"], first["status"], first["retry_after_s"]), (name, 429, 90))
            self.assertIn("Tell the user now", first["next_step"])
            self.assertEqual(len(self.requests), 1)
            self.assertEqual(self.command("detail", "--url", url)["status"], 429)
            self.assertEqual(self.requests, [])

    def test_a_request_held_back_names_the_wait_that_the_host_asked_for(self):
        with patch.dict(web._BLOCKED, clear=True):
            web.refused("shop.example", 429, "90")
            with self.assertRaises(HTTPError) as held:
                web._stop_if_refused("https://shop.example/2")
            self.assertEqual(refusal(held.exception), (429, "90"))

    def test_a_refusal_during_a_seat_check_stops_and_is_reported(self):
        self.answer(lambda url: (200, SHOP) if url == IKYU else (429, ""))
        with patch.object(host_turn, "DEFAULT_INTERVAL_S", 0.02):
            result = self.command("vacancy", "--url", IKYU, "--name", "Shop", "--days", "7", *WHEN)
        refused = [url for url in self.requests if url != IKYU]
        self.assertEqual((result["availability_status"], len(refused)), ("unknown", 1), result)
        self.assertIn("Ikyu", result["limited"]["next_step"])
        self.assertGreater(Cooldown("ikyu").remaining(), 0)
        self.assertFalse(Cooldown("ikyu").repeated)

    def test_a_refused_access_leaves_it_to_the_user(self):
        self.answer(lambda url: (403, ""))
        result = self.command("detail", "--url", IKYU)
        self.assertEqual((result["status"], result["retry"], len(self.requests)), (403, "user", 1))

    def test_browser_http_caches_get_on_disk_and_omits_xhr_header(self):
        seen_headers = []
        calls = []

        class Session:
            def request(self, method, url, headers=None, **_):
                calls.append((method, url))
                seen_headers.append(dict(headers or {}))
                return argparse.Namespace(status_code=200, text='{"ok": true}', headers={})

        url = "https://restaurant.ikyu.com/api/v2/t/suggestions?q=ginza"
        with patch.object(browser_http, "_get_curl_session", return_value=Session()):
            sess = browser_http.BrowserSession()
            self.assertEqual(sess.fetch_text("https://restaurant.ikyu.com/search", url), (200, '{"ok": true}'))
            web._PAGES.clear()
            self.assertEqual(sess.fetch_text("https://restaurant.ikyu.com/search", url), (200, '{"ok": true}'))
        self.assertEqual(len(calls), 1)
        self.assertNotIn("X-Requested-With", seen_headers[0])
        self.assertNotIn("Origin", seen_headers[0])

        # POST requests still include Origin
        with patch.object(browser_http, "_get_curl_session", return_value=Session()):
            sess.fetch_text(
                "https://restaurant.ikyu.com/search",
                "https://restaurant.ikyu.com/api/v2/graphql",
                method="POST",
                body="{}",
            )
        self.assertEqual(seen_headers[-1].get("Origin"), "https://restaurant.ikyu.com")

        # TABETAI_NO_CACHE=1 bypasses the disk cache
        with patch.dict("os.environ", {"TABETAI_NO_CACHE": "1"}), \
                patch.object(browser_http, "_get_curl_session", return_value=Session()):
            web._PAGES.clear()
            self.assertEqual(sess.fetch_text("https://restaurant.ikyu.com/search", url), (200, '{"ok": true}'))
        self.assertEqual(len(calls), 3)

    def test_host_pacing_persists_across_processes(self):
        slept = []
        with patch.object(host_turn, "DEFAULT_INTERVAL_S", 0.5), \
                patch.object(host_turn.time, "sleep", side_effect=slept.append):
            host_turn._NEXT_START.clear()
            browser_http._take_turn(IKYU)
            self.assertEqual(slept, [])
            # Simulate a fresh process: in-memory schedule is gone, disk pace remains.
            host_turn._NEXT_START.clear()
            browser_http._take_turn(IKYU)
        self.assertEqual(len(slept), 1)
        self.assertGreater(slept[0], 0.0)

    def test_each_site_keeps_its_own_spacing(self):
        """Measured sites go faster. Two requests may go together after a pause, at the same average rate."""
        for url, waits in (("https://www.hotpepper.jp/strJ001234567/", [0, 0, 0.2, 0.4]), (IKYU, [0, 0.25, 0.5, 0.75]),
                           ("https://www.google.com/maps", [0, 0, 0.3, 0.6]), ("https://omakase.in/r/ab", [0, 0.5, 1.0, 1.5])):
            slept = []
            with patch.object(host_turn, "DEFAULT_INTERVAL_S", 0.5), patch.object(host_turn, "_NEXT_START", {}), \
                    patch.object(host_turn, "_shared_start", return_value=0.0), \
                    patch.object(host_turn, "replace_file"), \
                    patch.object(host_turn.time, "monotonic", return_value=0.0), \
                    patch.object(host_turn.time, "sleep", side_effect=slept.append):
                for _ in waits:
                    browser_http._take_turn(url)
            self.assertEqual([round(x, 2) for x in slept], [x for x in waits if x])

    @staticmethod
    def queued(waiting):
        """Whether one request has the turn and this many stand behind it."""
        turns = host_turn._TURNS.get("www.hotpepper.jp")
        return bool(turns and turns._busy and len(turns._waiting) == waiting)

    def test_a_waiting_shop_page_goes_before_more_reviews_and_the_next_list_page(self):
        import threading
        import time

        first_may_go, start = threading.Event(), host_turn._wait

        def wait_for_start(host, rule):
            first_may_go.wait(5)  # until every request stands in the queue
            start(host, rule)

        site, sent = "https://www.hotpepper.jp", []

        def ask(path):
            browser_http._take_turn(site + path)
            sent.append(path)

        with patch.object(host_turn, "DEFAULT_INTERVAL_S", 0.2), patch.object(host_turn, "_NEXT_START", {}), \
                patch.object(host_turn, "_shared_start", return_value=0.0), \
                patch.object(host_turn, "replace_file"), patch.object(host_turn, "_TURNS", {}), \
                patch.object(host_turn, "_wait", wait_for_start):
            asked = ["/strJ001/", "/strJ002/", "/strJ003/", "/SA11/Y015/G013/bgn2/", "/strJ001/report/", "/strJ001/food/"]
            threads = [threading.Thread(target=ask, args=(path,)) for path in asked]
            for n, thread in enumerate(threads):
                thread.start()
                until = time.monotonic() + 5
                while time.monotonic() < until and not self.queued(n):
                    time.sleep(0.001)
            first_may_go.set()
            for thread in threads:
                thread.join(5)
        self.assertEqual(sent, [*asked[:3], "/strJ001/food/", "/strJ001/report/", "/SA11/Y015/G013/bgn2/"])

    def test_a_refused_request_that_the_caller_sends_holds_the_next_one(self):
        url = "https://seats.example/ask"
        self.addCleanup(web._BLOCKED.pop, "seats.example", None)
        request = Request(url)
        limit = HTTPError(url, 429, "Too Many Requests", {"Retry-After": "90"}, None)
        with patch("urllib.request.urlopen", side_effect=limit) as sent:
            for _ in range(2):
                with self.assertRaises(HTTPError) as held, web.urlopen(request, 1):
                    pass
        sent.assert_called_once()
        self.assertEqual(429, refusal(held.exception)[0])

    def test_google_ratings_go_before_the_newest_reviews(self):
        ratings = "https://www.google.com/maps/preview/place?pb=x"
        newest = "https://www.google.com/httpservice/web/PrivateLocalSearchUiDataService/GetLocalBoqProxy?reqpld=x"
        self.assertLess(web._rank(ratings), web._rank(newest))
        with web.ahead():  # while the host thinks, the slow answer starts first
            self.assertLess(web._rank(newest), 0)
        self.assertLess(web._rank(ratings), web._rank(newest))

    def test_newest_reviews_go_ahead_only_while_the_host_thinks(self):
        from tabetai.providers.clients import google_places

        ranks = []

        def fetch(url, timeout):
            ranks.append(web._rank(url))
            raise OSError("offline")

        for ahead in (True, False):
            with patch.object(google_places, "reviews_union", return_value={}), \
                    patch.object(google_places, "Cooldown") as pause:
                pause.return_value.remaining.return_value = 0
                google_places.reviews_chosen("0x1:0x2", ahead=ahead, fetch=fetch)
        self.assertEqual(ranks, [-1, 1])

    def test_only_ikyu_gets_a_second_connection_while_the_first_is_busy(self):
        first, second = object(), object()
        # Without curl_cffi there is one connection only, and the nested request below would wait for itself.
        with patch.object(browser_http, "_curl_requests", object()), \
                patch.object(browser_http, "_second_session", return_value=second):
            with browser_http._connection("restaurant.ikyu.com", first) as one, browser_http._connection("restaurant.ikyu.com", first) as two:
                self.assertEqual((first, second), (one, two))
                self.assertTrue(browser_http._CURL_CALL_LOCK.locked() and browser_http._SECOND_LOCK.locked())
            with browser_http._connection("www.opentable.com", first) as other:
                self.assertIs(first, other)
            self.assertFalse(browser_http._CURL_CALL_LOCK.locked() or browser_http._SECOND_LOCK.locked())

    def test_ikyu_shop_pages_take_the_curl_lock_in_mix_rank_order(self):
        import threading
        import time

        browser_http.order_ikyu_shop_reads(["11", "22", "33"])
        seen = []
        ready = threading.Barrier(3)

        def read(vid, delay):
            ready.wait()
            time.sleep(delay)
            with browser_http.ikyu_shop_page(vid):
                seen.append(vid)
                time.sleep(0.02)
            browser_http.finish_ikyu_shop_read(vid)

        threads = [
            threading.Thread(target=read, args=("33", 0.0)),
            threading.Thread(target=read, args=("11", 0.01)),
            threading.Thread(target=read, args=("22", 0.02)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)
        self.assertEqual(seen, ["11", "22", "33"])
        with browser_http.ikyu_shop_page("99"):
            seen.append("99")
        self.assertEqual(seen[-1], "99")

    def test_an_ikyu_shop_that_never_finishes_does_not_hold_the_next_one_forever(self):
        import threading

        browser_http.order_ikyu_shop_reads(["11", "22"])
        self.addCleanup(browser_http.order_ikyu_shop_reads, [])
        read = threading.Event()

        def second():
            with browser_http.ikyu_shop_page("22"):
                read.set()

        with patch.object(browser_http, "_IKYU_SHOP_WAIT_S", 0.05):
            threading.Thread(target=second, daemon=True).start()
            self.assertTrue(read.wait(2))

    def test_an_ikyu_shop_lets_the_next_one_go_once_its_answer_is_in(self):
        browser_http.order_ikyu_shop_reads(["11", "22"])
        self.addCleanup(browser_http.order_ikyu_shop_reads, [])
        with self.assertRaises(OSError), browser_http.ikyu_shop_page("11"):
            raise OSError("the ordinary page is still to be tried")
        self.assertNotIn("11", browser_http._IKYU_SHOP_DONE)
        with browser_http.ikyu_shop_page("11"):
            pass
        self.assertIn("11", browser_http._IKYU_SHOP_DONE)

    def test_a_failed_ikyu_shop_lets_the_next_one_read(self):
        from types import SimpleNamespace

        from tabetai.application.recommendation.reading import Reader
        from tabetai.providers.adapters import ikyu

        rows = [{"provider": "ikyu", "url": f"https://restaurant.ikyu.com/{n}", "name": n} for n in ("100011", "100022")]
        catalog = ikyu.IkyuCatalog()
        catalog.order_shop_reads(rows)
        self.addCleanup(browser_http.order_ikyu_shop_reads, [])
        reader = object.__new__(Reader)
        reader._run, reader.causes = SimpleNamespace(catalog=catalog), {}
        reader._start_reviews = lambda row: None
        with patch.object(Reader, "_load_page", side_effect=OSError("down")):
            self.assertEqual(reader._read(rows[0]), {"_enrich_failed": True})
        self.assertIn("100011", browser_http._IKYU_SHOP_DONE)

    def test_ikyu_shortlist_defers_graphql_until_menus(self):
        from tabetai.providers.adapters import ikyu

        gql_calls = []
        catalog = ikyu.IkyuCatalog(
            fetch_fn=lambda url, locale="tw": SHOP,
            graphql_fn=lambda query, variables, **_: (gql_calls.append(variables) or {}),
        )
        info = catalog.enrich_shortlist({"url": IKYU, "id": "100001"}, "tw")
        self.assertTrue(info["_courses_deferred"])
        self.assertEqual(gql_calls, [])
        menus = catalog.menus({"url": IKYU, "id": "100001"}, "tw", info)
        self.assertFalse(menus["_courses_deferred"])
        self.assertEqual(len(gql_calls), 1)

    def test_a_broken_course_page_keeps_the_rest_and_is_named(self):
        self.answer(lambda url: (500, "") if "/course/" in url else (200, SHOP))
        result = self.command("detail", "--url", HOTPEPPER)
        self.assertEqual((result["provider"], result["courses"], result["read_failed"]), ("hotpepper", [], ["courses"]))
        self.answer(lambda url: (429, "") if "/course/" in url else (200, SHOP))
        self.assertEqual(self.command("detail", "--url", HOTPEPPER)["status"], 429)

    def test_a_day_without_a_mark_is_unknown_not_full(self):
        self.answer(lambda url: (200, SHOP))
        for mark, slot, status in ((None, None, "unknown"), ("？", None, "unknown"), ("×", False, "unavailable"),
                                   ("◎", None, "date_only")):
            with patch.object(hotpepper, "parse_calendar", return_value={"20990114": mark} if mark else {}):
                result = self.command("booking-check", "--url", HOTPEPPER, *WHEN)
            self.assertEqual((result["slot_available"], result["availability_status"]), (slot, status), mark)

    def test_a_waitlist_goes_on_when_one_provider_is_paused(self):
        Cooldown("ikyu").start()
        self.answer(lambda url: (200, SHOP))
        with TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "wait.json")
            for url in (IKYU, HOTPEPPER):
                self.command("waitlist", "--file", path, "add", "--name", "Shop", "--url", url, "--area", "Ginza",
                             "--people", "2", *WHEN)
            result = self.command("waitlist", "--file", path, "check")
        self.assertEqual([r["availability_status"] for r in result["results"]], ["unknown", "unknown"])
        self.assertIn("Ikyu", result["results"][0]["limited"]["next_step"])
        self.assertNotIn("limited", result["results"][1])


class ChromeRefusalTest(Offline):
    """Without curl_cffi the same rules hold for the browser route."""

    def chrome(self, status):
        test = self

        class Chrome(browser_http.BrowserSession):
            def _ensure_started(self): pass
            def _wait_ready(self, wait_ms=0): pass

            def _call(self, method, params=None):
                script = (params or {}).get("expression", "")
                if method == "Page.navigate":
                    test.requests.append(params["url"])
                    return {}
                if "responseStatus" in script:
                    return {"result": {"value": status}}
                if "fetch(" in script:
                    test.requests.append("fetch")
                    return {"result": {"value": json.dumps({"status": status, "text": "{}"})}}
                return {"result": {"value": SHOP}}

        for item in (patch.object(browser_http, "_get_curl_session", return_value=None),
                     patch.object(browser_http, "get_session", return_value=Chrome())):
            item.start()
            self.addCleanup(item.stop)

    def test_the_browser_route_stops_on_a_refusal(self):
        for status in (403, 429):
            self.chrome(status)
            result = self.command("detail", "--url", IKYU)
            self.assertEqual((result["status"], len(self.requests)), (status, 1))

    def test_a_readable_page_still_works(self):
        self.chrome(200)
        self.assertEqual(self.command("detail", "--url", IKYU)["provider"], "ikyu")


class TableCheckReadTest(Offline):
    def test_failed_reads_are_not_empty_answers(self):
        def broken(url, **_):
            raise OSError("no answer")
        catalog = tablecheck.TableCheckCatalog(api_key="", web_fetch_fn=broken)
        with self.assertRaises(OSError):
            catalog.menus({"id": "demo"})


class PrimaryDiscoveryTest(Offline):
    def test_primary_discovery_receives_only_supported_preferences(self):
        from tabetai.application.recommendation.reading import Reader

        for name in ("ikyu", "tablecheck", "hotpepper", "tabelog"):
            with self.subTest(name=name), TemporaryDirectory() as directory, \
                 patch.object(Reader, "background"), \
                 patch("tabetai.application.recommendation.candidates.discover_with_region",
                       side_effect=ValueError("discovery reached")) as discover:
                response = self.command("recommend", "--provider", name, "--area", "ginza", "--budget", "6000",
                                 "--meal", "dinner", "--prefer", "private_room", "--out-dir", directory)
                self.assertTrue(discover.called, response)
                query = discover.call_args.args[1]
                expected = (None, None, False) if name == "tabelog" else ("dinner", 6000, True)
                self.assertEqual((query.meal, query.budget_max, query.private_room), expected)
