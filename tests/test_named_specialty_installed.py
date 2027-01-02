"""Installed CLI acceptance. Every response is fictional, offline and query-sensitive."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]


def fixture_command(installed, out_dir, *, case="mango"):
    """Run the packaged entry and native iFoodie adapter; only transport is synthetic."""
    env = {**os.environ, "HOME": str(out_dir), "TABETAI_NO_CACHE": "1", "TABETAI_GOOGLE": "0",
           "TABETAI_UPDATE_CHECK": "0", "TABETAI_STATS": "0", "PYTHONDONTWRITEBYTECODE": "1"}
    completed = subprocess.run([sys.executable, "-B", "-I", str(Path(__file__).resolve()), "--case",
                                str(Path(installed).resolve()), str(out_dir), case],
                               cwd=out_dir, env=env, capture_output=True, text=True, timeout=90)
    if completed.returncode:
        raise AssertionError(completed.stderr + completed.stdout)
    return json.loads(completed.stdout)


def run_case(bundle, out, case):
    import io
    from contextlib import ExitStack, redirect_stdout
    from urllib.parse import parse_qs, urlsplit
    from unittest.mock import patch
    sys.path.insert(0, str(bundle / "lib"))
    from tabetai import cli
    from tabetai.providers.adapters.ifoodie import IFoodieCatalog
    assert Path(cli.__file__).resolve().is_relative_to(bundle)
    ident = "a" * 24
    area, query = ("台北", "草莓") if case == "strawberry" else ("台南", "芒果冰")
    row = {"id": ident, "name": "示範冰舖", "store_name": "示範冰舖", "address": area+"市示範街152號",
           "city": area+"市", "admin_name": "示範區", "rating": 4.6, "review_cnt": 1200, "avg_price": 120,
           "lat": 23.0, "lng": 120.2, "categories": ["冰品", "甜點"]}
    title = "草莓蛋糕" if case == "strawberry" else "芒果冰"
    calls, queries = [], []

    def http(request, timeout):
        parsed = urlsplit(request.full_url)
        params = parse_qs(parsed.query)
        calls.append(parsed.path)
        if parsed.path == "/api/restaurant/explore/":
            terms = params.get("q", [""])
            queries.extend(terms)
            data = [row] if terms == [query] and not case.startswith("official") else []
        elif parsed.path == f"/api/restaurant/{ident}/":
            data = {**row, "dish_names": [query], "ai_intro": query}
            if case == "closed":
                data["opening_hours"] = "temporarily closed"
            if case == "conflict":
                data.update(id="b"*24, address=area+"市示範街154號")
        elif parsed.path == f"/api/restaurant/{ident}/dish/":
            data = [] if params.get("offset", ["0"]) != ["0"] or case == "hints" else [
                {"id": "c"*24, "name": title, "recommend_cnt": 2, "serving": case != "not_serving", "price": 5000 if case == "expensive_item" else 120,
                 **({"min_people": 8} if case == "group_only" else {})}]
        elif parsed.path == "/api/checkin/":
            data = [{"id": "d"*24, "message": query}]
        elif parsed.path in (f"/api/restaurant/{ident}/photos/", f"/api/restaurant/{ident}/menu/"):
            data = []
        else:
            raise AssertionError(f"Unexpected fixture request: {parsed.path}")
        return json.dumps({"success": True, "response": data, "info": {"pages": 1, "hits": len(data)}}).encode()

    catalog = IFoodieCatalog(opener=http)
    command = ["recommend", "--area", area, "--market", "TW", "--dish", query,
               "--people", "2", "--lang", "en", "--limit", "3", "--with-compare",
               "--search-pages", "1", "--out-dir", str(out)]
    if case == "host_mango":
        command += ["--muse-assist", str(out / "host")]
    if case == "dated":
        command += ["--date", "2027-02-01", "--time", "12:00"]
    if case == "allergy":
        command += ["--allergy", "peanuts"]
    if case == "wish":
        command += ["--wish", "only a quiet room"]
    if case in ("over_budget", "official_unpriced"):
        command += ["--budget", "20"]
    if case == "expensive_item":
        command += ["--budget", "250"]
    if case == "within_budget":
        command += ["--budget", "200"]
    escaped = []
    def forbid(*args, **kwargs):
        escaped.append(True)
        raise AssertionError("A real network operation was attempted")
    from datetime import datetime, timezone
    parser = cli.parse_args
    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            moment = datetime(2027, 1, 3, tzinfo=timezone.utc)
            return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)
    def fixture_parse(*a, **kw):
        with patch("datetime.datetime", FixtureClock):
            return parser(*a, **kw)
    with ExitStack() as stack:
        stack.enter_context(patch("tabetai.cli.parse_args", side_effect=fixture_parse))
        from tabetai.providers.adapters.google_maps import GoogleMapsCatalog
        from tabetai.domain.google_place import place_id
        from tabetai.providers.official_menu import read_site
        raw_map = {"place_id": place_id("0x123:0x456"), "name": "Fixture Ice Shop", "address": "152 Fictional Road",
                   "lat": 23.0, "lng": 120.2, "site": "https://menu.example/", "rating": 4.6, "reviews": 400,
                   "telephone": None, "kinds": ["Dessert restaurant"],
                   "url": "https://www.google.com/maps?cid=1110"}
        def map_find(term, *args, **kw):
            if term == area:
                return [{"lat": 23.0, "lng": 120.2}]
            return [raw_map] if case.startswith("official") and query in term else []
        maps = GoogleMapsCatalog(find=map_find, read=lambda *a, **kw: raw_map, reviews=lambda *a, **kw: {})
        def official_fetch(url, **options):
            calls.append("fixture:official-site")
            address = "154 Fictional Road" if case == "official_mismatch" else raw_map["address"]
            return (f'<p>{raw_map["name"]}</p><p>{address}</p><script type="application/ld+json">' +
                    json.dumps({"@type": "Menu", "hasMenuItem": [{"@type": "MenuItem", "name": query}]}) + "</script>")
        maps.branch_menu = lambda r, market: read_site(r, fetch=official_fetch, market=market)
        if case.startswith("official"):
            stack.enter_context(patch.dict(os.environ, {"TABETAI_BRANCH_MENUS": "1"}))
        stack.enter_context(patch("tabetai.providers.adapters.google_maps.create_catalog", return_value=maps))
        stack.enter_context(patch("tabetai.providers.registry.beside", return_value=({"ifoodie": catalog}, {})))
        stack.enter_context(patch("tabetai.providers.registry.partners", return_value={}))
        stack.enter_context(patch("tabetai.providers.shared_pool.start", return_value=None))
        stack.enter_context(patch("tabetai.providers.registry.directory_catalogs", return_value={"ifoodie": catalog}))
        stack.enter_context(patch("tabetai.commands.recommendation._google_facts", return_value=None))
        stack.enter_context(patch("tabetai.providers.knowledge_index.start"))
        stack.enter_context(patch("tabetai.providers.learned_menu.read", return_value={}))
        for target in ("socket.getaddrinfo", "socket.socket.connect", "urllib.request.urlopen"):
            stack.enter_context(patch(target, side_effect=forbid))
        stdout = stack.enter_context(redirect_stdout(io.StringIO()))
        try:
            cli.main(command)
        except SystemExit as exc:
            if exc.code not in (None, 0):
                raise RuntimeError((stdout.getvalue(), queries, calls)) from exc
    assert not escaped, "An unexpected network operation was attempted and swallowed"
    if case == "host_mango":
        delivery = json.loads((out/"host"/"delivery.json").read_text("utf-8"))
        return {"summary": delivery, "queries": queries, "calls": calls}
    return {"summary": json.loads(stdout.getvalue()), "queries": queries, "calls": calls}


class InstalledPublicSpecialtyTest(TestCase):
    def test_named_public_item_and_negatives(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            bundle = root / "bundle"
            subprocess.run([sys.executable, str(ROOT/"tools/build_muse_bundle.py"), "--host", "muse", str(bundle)],
                           check=True, capture_output=True, cwd=root)
            for case in ("mango", "host_mango", "strawberry", "hints", "allergy", "conflict", "not_serving", "closed", "dated", "official", "official_mismatch", "wish", "over_budget", "within_budget", "official_unpriced", "expensive_item", "group_only"):
                with self.subTest(case=case):
                    out = root / case
                    out.mkdir()
                    run = fixture_command(bundle, out, case=case)
                    summary = run["summary"]
                    if case == "host_mango":
                        self.assertEqual(summary["cards"], [])
                        self.assertFalse(summary.get("pick"))
                        self.assertFalse(summary.get("comparison"))
                        self.assertEqual([r["printed_title"] for r in summary["named_food_advisories"]], ["芒果冰"])
                        # Real host exchange delivered only the dedicated non-pick widget.
                        html = Path(summary["food_leads_html"]).read_text("utf-8")
                        self.assertIn("芒果冰", html)
                        self.assertIn("示範冰舖", html)
                        self.assertNotIn("href=", html)
                        continue
                    if case in ("official", "official_mismatch"):
                        self.assertEqual(run["calls"].count("fixture:official-site"), 1)
                        self.assertEqual(summary["discovery"]["named_food_evidence_counts"]["optional_branch_reads"], 1)
                    if case == "official":
                        self.assertEqual(len(summary["restaurants"]), 1)
                        row = summary["restaurants"][0]
                        self.assertEqual(row["verified_named_food"]["source_provider"], "official")
                        self.assertEqual(row["verified_named_food"]["printed_title"], "芒果冰")
                        self.assertEqual(row["food_match"]["item"], "芒果冰")
                        self.assertIn("Branch menu (official): 芒果冰.", Path(row["card_html"]).read_text("utf-8"))
                        self.assertEqual(summary["named_food_advisories"], [])
                        continue
                    self.assertEqual(summary["restaurants"], [])
                    self.assertEqual(summary["more_restaurants"], [])
                    self.assertFalse(summary["pick"])
                    self.assertIsNone(summary["compare_html"])
                    self.assertEqual(summary["named_food_recommendation"]["matched"], 0)
                    leads = summary["named_food_advisories"]
                    if case in ("mango", "strawberry", "within_budget"):
                        self.assertEqual(len(leads), 1, (run["queries"], run["calls"], summary["discovery"]))
                        self.assertEqual(leads[0]["printed_title"], "芒果冰" if case != "strawberry" else "草莓蛋糕")
                        self.assertEqual(leads[0]["basis"], "same_branch_public_named_specialty")
                        self.assertEqual(leads[0]["url"], "https://ifoodie.tw/restaurant/" + "a"*24)
                    else:
                        self.assertEqual(leads, [])
                    if not case.startswith("official"):
                        counts = summary["discovery"]["named_food_evidence_counts"]
                        self.assertLessEqual(counts["optional_branch_reads"] + counts["deferred_native_reads"], 1)


if __name__ == "__main__" and sys.argv[1:2] == ["--case"]:
    print(json.dumps(run_case(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]), ensure_ascii=False))
