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
    area, query = ("台北", "草莓") if "strawberry" in case else ("台南", "芒果冰")
    row = {"id": ident, "name": "示範冰舖", "store_name": "示範冰舖", "address": area+"市示範街152號",
           "city": area+"市", "admin_name": "示範區", "rating": 4.6, "review_cnt": 1200, "avg_price": 120,
           "lat": 23.0, "lng": 120.2, "categories": ["冰品", "甜點"]}
    title = "草莓蛋糕" if "strawberry" in case else "芒果冰"
    calls, queries = [], []
    several = case.startswith("pool_")
    observed = case.startswith("pool_observed_")
    # The live-shaped native listing has no dish_names field. The mango
    # branch was chosen by its branch name; the strawberry branch by native
    # query position. Preserve those shapes in otherwise fictional rows.
    native_target_n = 1 if observed and "strawberry" in case else 15
    active_id = f"{native_target_n:024x}"
    observed_titles = {
        "pool_observed_mango": "銅鍋芒果雪花冰",
        "pool_observed_icecream": "銅鍋芒果冰淇淋",
        "pool_observed_mango_milk": "芒果牛奶",
        "pool_observed_other_family": "紅豆牛奶雪花冰",
        "pool_observed_negated": "銅鍋無芒果雪花冰",
        "pool_observed_strawberry": "101草莓塔",
        "pool_observed_strawberry_flavor": "101草莓味蛋糕",
        "pool_observed_strawberry_interior": "神秘101草莓塔",
        "pool_observed_strawberry_negated": "101不含草莓塔",
    }
    many = [{**row, "id": f"{n:024x}", "name": f"示範{n:02d}號店", "store_name": f"示範{n:02d}號店",
             "address": f"{area}市示範路{n * 11}號", "ifoodie_rating": 4.90 - n * .03,
             "visit_cnt": 1200 - n * 23, "lat": 23.0 + n * .006,
             # Only the lower-ranked listing has a native dish hint. Review keywords on
             # all other listings must neither win the probe nor count as evidence.
             "dish_names": [query] if n == 15 else ["布丁"],
             "primary_checkin": {"message": query, "user": {"display_name": "private fixture author"}}}
            for n in range(1, 21)] if several else []
    if observed:
        for n, place in enumerate(many, 1):
            place.pop("dish_names")
            if n == native_target_n and "strawberry" not in case:
                place["name"] = place["store_name"] = f"{query}示範甜點"
    by_id = {r["id"]: r for r in many}

    def http(request, timeout):
        parsed = urlsplit(request.full_url)
        params = parse_qs(parsed.query)
        calls.append(parsed.path)
        bits = parsed.path.strip("/").split("/")
        branch = by_id.get(bits[2]) if len(bits) >= 3 else None
        if branch and len(bits) == 3:
            data = dict(branch)
            if case == "pool_identity":
                data["id"] = "f" * 24
        elif branch and bits[3:] == ["dish"]:
            if case == "pool_unreadable":
                raise OSError("Fictional provider unavailable")
            data = [] if params.get("offset", ["0"]) != ["0"] else [
                {"name": observed_titles.get(case, title) if branch["id"] == active_id and case != "pool_unrelated" else "布丁",
                 **({} if case == "pool_missing_id" else {"id": "i123"}),
                 **({"min_people": 6} if case == "pool_terms" else {}),
                 **({"restaurant_id": "f"*24} if case == "pool_wrong_item_branch" else {})}]
        elif parsed.path == "/api/restaurant/explore/":
            terms = params.get("q", [""])
            queries.extend(terms)
            data = (many if several else [row]) if terms == [query] and not case.startswith("official") else []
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
    if several:
        command[command.index("--lang")+1] = "zh-TW"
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
        if several:
            # Exercise the shipped default registry and sidecar route. Replace provider
            # I/O, not routing or evidence selection. Source metadata/cooldowns are real.
            class EmptyCatalog:
                def listing(self, query):
                    return []
                def search(self, query):
                    return []
            for provider in ("inline", "opentable", "tripadvisor"):
                stack.enter_context(patch("tabetai.providers.adapters." + provider + ".create_catalog",
                                          return_value=EmptyCatalog()))
            stack.enter_context(patch("tabetai.providers.adapters.ifoodie.create_catalog", return_value=catalog))
        else:
            stack.enter_context(patch("tabetai.providers.registry.beside", return_value=({"ifoodie": catalog}, {})))
            stack.enter_context(patch("tabetai.providers.registry.partners", return_value={}))
            stack.enter_context(patch("tabetai.providers.registry.directory_catalogs", return_value={"ifoodie": catalog}))
        stack.enter_context(patch("tabetai.providers.shared_pool.start", return_value=None))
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
            for case in ("mango", "host_mango", "strawberry", "hints", "allergy", "conflict", "not_serving", "closed", "dated", "official", "official_mismatch", "wish", "over_budget", "within_budget", "official_unpriced", "expensive_item", "group_only",
                         "pool_mango", "pool_strawberry", "pool_unrelated", "pool_missing_id",
                         "pool_wrong_item_branch", "pool_terms", "pool_identity", "pool_unreadable",
                         "pool_observed_mango", "pool_observed_icecream", "pool_observed_mango_milk",
                         "pool_observed_other_family", "pool_observed_negated", "pool_observed_strawberry",
                         "pool_observed_strawberry_flavor", "pool_observed_strawberry_interior",
                         "pool_observed_strawberry_negated"):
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
                    if case.startswith("pool_"):
                        query = "草莓" if "strawberry" in case else "芒果冰"
                        self.assertIn(query, run["queries"])
                        counts = summary["discovery"]["named_food_evidence_counts"]
                        self.assertEqual(counts["providers_in_pool"].get("ifoodie"), 20)
                        self.assertGreater(counts["providers_assessed"].get("ifoodie", 0), 1)
                        trace = counts["deferred_probe"]
                        observed = case.startswith("pool_observed_")
                        reason = ("native_query_order" if "strawberry" in case else "branch_name_hint") if observed else "listed_dish_hint"
                        self.assertEqual(trace["selection"], reason)
                        self.assertEqual(trace["logical_branch_limit"], 1)
                        self.assertGreater(trace["distinct_native_branches"], 1)
                        self.assertEqual(trace["uninspected_native_branches"], trace["distinct_native_branches"] - 1)
                        self.assertEqual(counts["deferred_native_reads"] + counts["optional_branch_reads"], 1)
                        target_n = 1 if observed and "strawberry" in case else 15
                        selected = f"/api/restaurant/{target_n:024x}/"
                        details = [p for p in run["calls"] if len(p.strip("/").split("/")) == 3
                                   and p.startswith("/api/restaurant/") and "explore" not in p]
                        self.assertEqual(details, [selected])
                        self.assertLessEqual(len([p for p in run["calls"] if p.endswith("/dish/")]), 2)
                        self.assertNotIn("private fixture author", json.dumps(counts))
                        if observed:
                            expected_hits = case in ("pool_observed_mango", "pool_observed_strawberry")
                            self.assertEqual((trace["typed_titles"], trace["matching_typed_titles"]), (1, int(expected_hits)))
                            self.assertEqual(trace["outcome"], "public_named_specialty" if expected_hits else "no_matching_title")
                            self.assertEqual(len(leads), int(expected_hits))
                            if leads:
                                self.assertEqual(leads[0]["printed_title"], "101草莓塔" if "strawberry" in case else "銅鍋芒果雪花冰")
                            continue
                        expected = {"pool_mango": ("public_named_specialty",1,1), "pool_strawberry": ("public_named_specialty",1,1),
                                    "pool_unrelated": ("no_matching_title",1,0), "pool_missing_id": ("missing_item_id",0,0),
                                    "pool_wrong_item_branch": ("missing_native_receipt",0,0), "pool_terms": ("item_conditions",1,1),
                                    "pool_identity": ("identity_mismatch",0,0),
                                    "pool_unreadable": ("unreadable_page",0,0)}[case]
                        self.assertEqual((trace["outcome"], trace["typed_titles"], trace["matching_typed_titles"]), expected)
                        self.assertEqual(len(leads), int(expected[0] == "public_named_specialty"))
                        if leads:
                            self.assertEqual(leads[0]["printed_title"], query if query=="芒果冰" else "草莓蛋糕")
                        continue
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
