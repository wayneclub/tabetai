"""Real pinned admissions, ordinary CLI routing and synthetic branch evidence.

No provider transport, account, booking or personal preference data is used.
"""
from contextlib import ExitStack, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tabetai.application.food.request import FoodError
from tabetai.application.recommendation.context import apply_context_direction, prepare_context
from tabetai.application.recommendation.plan import plan_recommendation
from tabetai.commands.arguments import parse_args
from tabetai.commands.recommendation import _check_options
from tabetai.domain.context_evidence import native_locality, native_menu_title
from tabetai.providers.markets import resolve_destination, verified_context_scope
from tabetai import cli, entry

AS_OF = "2027-01-03T00:00:00Z"
CASES = (
    ("JP", "Tokyo", None, "occasion:new_year", "ozoni", "雑煮",
     "claim:regional:jp:p8-tokyo-ozoni-new-year"),
    ("KR", "Seoul", None, "occasion:kr_chuseok", "사과", "사과",
     "claim:regional:kr:p8-apple-chuseok"),
    ("TW", "Tainan", "2027-06-15", None, "芒果", "芒果",
     "claim:regional:tw:p8-tainan-mango-harvest"),
    ("TW", "Taipei", "2027-03-01", None, "草莓", "草莓",
     "claim:regional:tw:p8-taipei-strawberry-harvest"),
    ("US", "Los Angeles", None, "occasion:us_thanksgiving", "pumpkin pie", "Pumpkin pie",
     "claim:regional:us:p8-pumpkin-pie-thanksgiving"),
)


class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        moment = datetime(2027, 1, 3, tzinfo=timezone.utc)
        return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)


def argv(case, *extra):
    market, area, day, occasion, *_ = case
    return ["recommend", "--market", market, "--area", area, "--lang", "en", "--budget", "40",
            *(["--date", day] if day else []),
            *(["--occasion-id", occasion] if occasion else []), *extra]


def parsed(values):
    with patch("datetime.datetime", FixtureClock):
        args = parse_args(values)
    args.destination = resolve_destination(args.area, args.market)
    return args


def context(args):
    return prepare_context(args, scope_resolver=verified_context_scope, as_of=AS_OF)


def forbidden(*args, **kw):
    raise AssertionError("network prohibited")


class QueryCatalog:
    """Results genuinely depend on the actual query, not on fixture market."""
    def __init__(self):
        self.searches, self.details = [], []

    def search(self, query):
        self.searches.append(query)
        relevant = (query.keyword or "").casefold() == "pumpkin pie"
        out = []
        for i in range(1, 6):
            ident = str(100+i)
            row = dict(provider="opentable", id=ident, market="US",
                       name=f"Fictional Venue {i}", url=f"https://www.opentable.com/restaurant/profile/{100+i}",
                       rating=4.5-i*.01, reviews=300, available_times=[],
                       area_genre="Los Angeles / Bakery")
            if i != 4:
                row.update(native_locality("opentable", ident, "restaurant.address",
                    city="San Diego" if i == 3 else "Los Angeles", region="CA", country="US"))
            if relevant:
                row["_fixture_query_matched"] = True
            out.append(row)
        return out

    def enrich(self, row, locale, **kw):
        self.details.append(row["id"])
        if row.get("_fixture_query_matched") and row["id"] in {"101", "102", "103", "104"}:
            title = "House pumpkin pie"
            return {"id": row["id"], "provider": "opentable", "online_booking": False,
                    "menu": [{"name": title, "source": "menu",
                             **native_menu_title("opentable", row["id"], "restaurantProfile.menus.menuData", title)}],
                    **({"menu_hints_only": True} if row["id"] == "102" else {})}
        return {"online_booking": False, "menu": [{"name": "Chocolate cake", "source": "menu"}]}


    from tabetai.providers.opentable_links import restaurant_id as _id
    restaurant_id = staticmethod(_id)
    context_directory_page = search
    context_lead_detail = enrich


class ContextDirectionRoutingTest(TestCase):
    def test_real_context_routes_native_label_and_preserves_explicit_intent(self):
        with ExitStack() as stack:
            stack.enter_context(patch("socket.socket.connect", side_effect=forbidden))
            stack.enter_context(patch("socket.getaddrinfo", side_effect=forbidden))
            stack.enter_context(patch("urllib.request.urlopen", side_effect=forbidden))
            for case in CASES:
                market, area, day, occasion, named, native, claim = case
                with self.subTest(market=market, area=area):
                    broad = parsed(argv(case))
                    ranker = context(broad)
                    self.assertEqual(ranker.summary()["status"], "provisional_only")
                    self.assertFalse(ranker.selected)
                    self.assertEqual(ranker.directions[0]["claim_id"], claim)
                    self.assertEqual(ranker.directions[0]["search"], native)
                    apply_context_direction(broad, ranker)
                    self.assertIsNone(broad.keyword)

                    requested = parsed(argv(case, "--keyword", named))
                    before = requested.keyword, requested.genre, requested.dish
                    ranker = context(requested)
                    self.assertFalse(ranker.signals)
                    self.assertEqual(ranker.directions[0]["claim_id"], claim)
                    apply_context_direction(requested, ranker)
                    self.assertTrue(ranker.selected)
                    self.assertEqual(ranker.selection_source,"explicit_food")
                    self.assertEqual(requested.keyword,native)
                    self.assertEqual(requested.dish[0],native)
                    self.assertEqual(requested.genre,before[1])
                    self.assertTrue(set(before[2]).issubset(requested.dish))

                    contrary = parsed(argv(case, "--genre", "sushi"))
                    ranker = context(contrary)
                    self.assertFalse(ranker.directions)
                    self.assertEqual(contrary.genre, "sushi")
                    self.assertEqual(ranker.summary()["unknowns"], ["explicit_intent_preserved"])

                    chosen = parsed(argv(case, "--context-direction", claim))
                    ranker = context(chosen)
                    self.assertTrue(ranker.selected)
                    self.assertFalse(ranker.signals)
                    apply_context_direction(chosen, ranker)
                    query = plan_recommendation(chosen, QueryCatalog()).discovery_query(chosen, QueryCatalog())
                    self.assertEqual((query.keyword, query.dish, query.area), (native, (native,), area))
                    self.assertEqual(chosen.budget, 40)
                    self.assertEqual(chosen.date, day)

    def test_compatible_venue_genre_and_same_named_dish_are_intersections(self):
        jp=CASES[0]
        for suffix in (("--genre","washoku"),("--dish","雑煮"),("--keyword","年糕湯","--genre","washoku")):
            args=parsed(argv(jp,"--context-direction",jp[-1],*suffix))
            ranker=context(args)
            self.assertTrue(ranker.selected)
            apply_context_direction(args,ranker)
            self.assertEqual(args.keyword,"雑煮")
            self.assertEqual(args.dish[0],"雑煮")
        for suffix in (("--genre","sushi"),("--dish","ramen"),("--dish","雑煮","--context-flexible")):
            with self.assertRaises(FoodError):
                context(parsed(argv(jp,"--context-direction",jp[-1],*suffix)))
        with self.assertRaises(FoodError):
            context(parsed(argv(jp,"--context-flexible")))

    def test_selected_direction_fail_closed_for_contradictions_and_missing_scope(self):
        jp, tw = CASES[0], CASES[2]
        failures = [
            argv(jp, "--context-direction", "claim:unknown"),
            argv(jp, "--context-direction", jp[-1], "--genre", "sushi"),
            argv(jp, "--context-direction", jp[-1], "--allergy", "peanut"),
            argv(jp, "--context-direction", jp[-1], "--context-mode", "off"),
            argv(jp, "--context-direction", jp[-1], "--context-mode", "shadow"),
            argv(tw, "--context-direction", jp[-1]),
            argv(tw, "--context-direction", tw[-1], "--date", "2027-08-10"),
            argv(CASES[1], "--context-direction", CASES[1][-1], "--area", "South Korea"),
            argv(CASES[-1], "--context-direction", CASES[-1][-1], "--area", "Hollywood"),
        ]
        for values in failures:
            with self.subTest(values=values), self.assertRaises(FoodError):
                context(parsed(values))

    def test_real_muse_auto_handoff_memory_is_checked_not_path_only(self):
        case = CASES[0]
        with TemporaryDirectory() as folder:
            home = Path(folder)
            commands = []
            def fake_detach(directory, command):
                commands.append(command)
                return {"stage": "ready"}
            base = argv(case, "--detach", "--muse-assist", "auto")
            for chosen in (False, True):
                values = base + (["--context-direction", case[-1]] if chosen else [])
                with patch("sys.orig_argv", ["python", "tabelog.py", *values]), \
                     patch("pathlib.Path.home", return_value=home), \
                     patch("tabetai.application.host.host_exchange.detach", side_effect=fake_detach):
                    handoff = entry._handoff(values)
                    self.assertEqual(handoff()["stage"], "ready")
                command = commands[-1][2:]
                self.assertIn("--dietary-memory", command)
                self.assertEqual("--muse-once" in command, not chosen)
                self.assertEqual("--regional-alternatives" in command, not chosen)
                path = Path(command[command.index("--dietary-memory")+1])
                # An absent or explicitly empty file is not a preference.
                for empty in (None, "[]"):
                    if empty is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_text(empty)
                    args = parsed(command)
                    _check_options(args)
                    self.assertEqual(args.saved_needs, [])
                    self.assertTrue(context(args).directions)
                for contents in ("invalid json", json.dumps([
                        {"type": "allergy", "ingredient": "peanut", "person": "user", "scope": "always"}])):
                    path.write_text(contents)
                    args = parsed(command)
                    _check_options(args)
                    if chosen:
                        with self.assertRaises(FoodError):
                            context(args)
                    else:
                        self.assertFalse(context(args).directions)
                        self.assertIn("explicit_constraints_preserved", context(args).summary()["unknowns"])

    def test_query_dependent_pipeline_never_pads_selected_matches(self):
        case = CASES[-1]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            results, search_counts, detail_counts = {}, {}, {}
            for mode, extra in (
                    ("generic", []),
                    ("selected", ["--context-direction", case[-1]]),
                    ("ordinary_target", ["--keyword", case[4]])):
                catalog, output = QueryCatalog(), StringIO()
                def prepare(*args, **kw):
                    return prepare_context(*args, as_of=AS_OF, **kw)
                with ExitStack() as stack:
                    for target, kwargs in (
                        ("tabetai.commands.recommendation._sources", {"return_value": (catalog, None)}),
                        ("tabetai.commands.recommendation._google_facts", {"return_value": None}),
                        ("tabetai.application.recommendation.context.prepare_context", {"side_effect": prepare}),
                        ("tabetai.providers.knowledge_index.start", {}),
                        ("tabetai.providers.learned_menu.read", {"return_value": {}}),
                        ("socket.socket.connect", {"side_effect": forbidden}),
                        ("socket.getaddrinfo", {"side_effect": forbidden}),
                        ("urllib.request.urlopen", {"side_effect": forbidden})):
                        stack.enter_context(patch(target, **kwargs))
                    stack.enter_context(redirect_stdout(output))
                    cli.main(argv(case, *extra, "--provider", "opentable", "--search-pages", "1",
                                  "--out-dir", str(root / mode)))
                result = json.loads(output.getvalue())
                results[mode] = result
                search_counts[mode] = len(catalog.searches)
                detail_counts[mode] = len(catalog.details)
                self.assertTrue(all((q.keyword or "").casefold() == ("pumpkin pie" if mode != "generic" else "")
                                    for q in catalog.searches))
            self.assertEqual(search_counts, {"generic": 1, "selected": 1, "ordinary_target": 1})
            self.assertEqual(detail_counts["selected"], detail_counts["ordinary_target"])
            self.assertFalse(any(row.get("provisional_context") for row in results["generic"]["restaurants"]))
            emitted = results["selected"]["restaurants"]
            self.assertEqual([item["name"] for item in emitted], ["Fictional Venue 1"])
            self.assertTrue(emitted[0]["provisional_context"]["matches"])
            self.assertEqual(results["selected"]["context_recommendation"]["points_changed_candidates"], 0)

    def test_flexible_leads_are_separate_from_verified_cards_and_picks(self):
        case=CASES[-1]
        with TemporaryDirectory() as directory:
            results={}
            for mode,flags in (("strict",()),("flexible",("--context-flexible",))):
                catalog=QueryCatalog()
                values=argv(case,"--context-direction",case[-1],*flags,"--provider","opentable",
                            "--search-pages","1","--out-dir",str(Path(directory)/mode),"--with-compare")
                i=values.index("--budget");del values[i:i+2]
                output=StringIO()
                with ExitStack() as stack:
                    for target,kw in (
                        ("tabetai.cli.parse_args",{"side_effect":parsed}),
                        ("tabetai.commands.recommendation._sources",{"return_value":(catalog,None)}),
                        ("tabetai.commands.recommendation._google_facts",{"return_value":None}),
                        ("tabetai.application.recommendation.context.prepare_context",{"side_effect":lambda args,**kw:prepare_context(args,as_of=AS_OF,**kw)}),
                        ("tabetai.providers.knowledge_index.start",{}),
                        ("tabetai.providers.learned_menu.read",{"return_value":{}}),
                        ("socket.socket.connect",{"side_effect":forbidden}),
                        ("socket.getaddrinfo",{"side_effect":forbidden}),
                    ):
                        stack.enter_context(patch(target,**kw))
                    stack.enter_context(redirect_stdout(output))
                    cli.main(values)
                results[mode]=(json.loads(output.getvalue()),len(catalog.searches),len(catalog.details))
            strict,flex=results["strict"],results["flexible"]
            self.assertEqual((strict[1]+1,strict[2]),flex[1:])
            self.assertEqual([r["name"] for r in strict[0]["restaurants"]],
                             [r["name"] for r in flex[0]["restaurants"]])
            self.assertEqual(strict[0]["context_alternatives"],[])
            general=flex[0]["context_alternatives"]
            self.assertTrue(1<=len(general)<=3)
            self.assertNotIn("Fictional Venue 3",[r["name"] for r in general])
            self.assertTrue(all(r["context_status"]=="unverified" and r["requires_restaurant_confirmation"] for r in general))
            self.assertEqual(flex[0]["context_recommendation"]["context_general_alternatives"],len(general))
            for lead in general:
                self.assertNotIn(lead["name"],Path(flex[0]["compare_html"]).read_text())

    def test_invalid_selection_never_constructs_provider(self):
        case = CASES[-1]
        with patch("tabetai.commands.recommendation._sources", side_effect=forbidden) as source, \
             patch("tabetai.providers.knowledge_index.start", side_effect=forbidden) as cache, \
             redirect_stdout(StringIO()), self.assertRaises(SystemExit):
            cli.main(argv(case, "--context-direction", "claim:unknown"))
        source.assert_not_called()
        cache.assert_not_called()
