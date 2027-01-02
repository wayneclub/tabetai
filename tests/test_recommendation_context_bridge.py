"""Default reviewed context through the ordinary recommendation and host paths."""
from argparse import Namespace
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tabetai.application.recommendation.context import prepare_context, ContextRanking
from tabetai.application.recommendation import recommend
from tabetai.domain.context_fit import context_bonus
from tabetai.domain.meal_context import ContextSignal
from tabetai.domain.context_evidence import native_locality, native_menu_title
from tabetai.domain.ranking import _score
from tabetai.providers.markets import resolve_destination, verified_context_scope
from tabetai.storage.food_repository import FoodRepository
from tabetai.application.food.request import FoodError
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.recommendation import _render_card
from tabetai import cli
from tests.food_fixtures import claim, context

AS_OF = "2027-01-15T00:00:00Z"
SYDNEY = "place:au:nsw:sydney"
DIGEST = "a" * 64
MEAL_DAY = "2027-01-15"


def context_record(**kw):
    return context(schema_version=2, market="AU", destination_id=SYDNEY,
                   timezone="Australia/Sydney", **kw)


def sample_claim(number=1, **kw):
    record = claim(number, "dish_family:ramen", "contextual_affinity",
                   "context_concept:fixture-meal", schema_version=2,
                   scope={"region_ids": [SYDNEY], "months": [], "year": None,
                          "conditions": [{"intent_path": "/party_size", "operator": "eq", "value": 2}]}, **kw)
    return SimpleNamespace(market="AU", claim=record, sources=({"id": "source:demo", "kind": "publication"},),
                           canonical_subject="ramen", canonical_object="context_concept:fixture-meal",
                           release_sha256=DIGEST)


class FixtureRepository(FoodRepository):
    """Real bundled lexical identity registry, synthetic reviewed claim query."""
    def __init__(self, rows=()):
        super().__init__()
        self.rows, self.asked = rows, []

    def context_claims(self, market, as_of, **kw):
        self.asked.append((market, as_of, kw))
        return self.rows

    def provisional_context_claims(self, *args, **kw):
        return ()


def args_for(root, **kw):
    values = dict(area="Sydney", market="AU", destination=resolve_destination("Sydney", "AU"),
                  genre=None, keyword=None, dish=None, meal=None, date=None, time=None,
                  people=2, people_assumed=False, budget=None, temp=None, limit=5, lang="en", locale="en",
                  out_dir=str(root), with_compare=True, search_pages=1, availability_days=1,
                  provider="opentable", meal_context=None, context_mode=None,
                  context_weather_area=None, context_precipitation_mm=None)
    return Namespace(**{**values, **kw})


def locality(ident, city="Sydney", **kw):
    return native_locality("opentable", str(ident), "restaurant.address", city=city,
                           country="AU", **kw)


def row(n=1, **kw):
    city = kw.pop("city", "Sydney")
    value = {"id": str(n), "name": f"Fictional Venue {n}",
             "url": f"https://example.invalid/venue/{n}", "market": "AU",
             "provider": "opentable", "rating": 3.8, "reviews": 300,
             "area_genre": "Sydney / ramen", "available_times": []}
    # Structured source evidence, not query-derived city. Tests below
    # separately show that host text and conflicting observations abstain.
    value.update(locality(n, city) if city else {})
    return {**value, **kw}


def menu_item(title, ident=1, **kw):
    return {"name": title, "source": "menu",
            **native_menu_title("opentable", str(ident), "restaurantProfile.menus.menuData", title), **kw}


def raw_context(path, **kw):
    path.write_text(json.dumps(context_record(**kw)), encoding="utf-8")
    return path


def context_signal(**kw):
    return ContextSignal(**{**dict(subject_id="ramen", concept_id=None, channel="taste", claim_id="claim:demo:1",
                                  source_ids=("source:demo",), intent_paths=("/party_size",), release_sha256=DIGEST,
                                  basis="source_statement", scope_region_ids=(SYDNEY,), months=(), year=None,
                                  weather_source_id=None, weather_target_at=None), **kw})


class ContextBridgeTest(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = FixtureRepository([sample_claim()])

    def prepare(self, context_changes=None, **changes):
        path = raw_context(self.root / "intent.json", party_size=2, **(context_changes or {}))
        return prepare_context(args_for(self.root, meal_context=path, **changes), repository=self.repo,
                               scope_resolver=verified_context_scope, as_of=AS_OF)

    def direct(self, mode="apply", signals=None, **changes):
        return ContextRanking(args_for(self.root, **changes), self.repo, mode=mode, scope=SYDNEY,
                              signals=signals if signals is not None else [context_signal()],
                              resolver=verified_context_scope)

    def test_explicit_off_never_opens_repository(self):
        with patch("tabetai.application.recommendation.context.FoodRepository", side_effect=AssertionError):
            ranker = prepare_context(args_for(self.root, context_mode="off"))
            self.assertEqual(ranker.summary()["status"], "off")
            self.assertEqual(ranker.points(row()), 0)

    def test_ordinary_defaults_to_reviewed_apply_and_never_assumes_party(self):
        ranker = prepare_context(args_for(self.root), repository=self.repo,
                                 scope_resolver=verified_context_scope, as_of=AS_OF)
        self.assertEqual(ranker.summary()["origin"], "ordinary")
        self.assertEqual(ranker.summary()["mode"], "apply")
        self.assertEqual(ranker.points(row()), 2)
        self.assertEqual(ranker.summary()["status"], "applied")
        uncertain = prepare_context(args_for(self.root, people_assumed=True), repository=self.repo,
                                    scope_resolver=verified_context_scope, as_of=AS_OF)
        self.assertFalse(uncertain.signals)
        self.assertEqual(uncertain.points(row()), 0)

    def test_explicit_typed_occasion_and_sidecar_agree(self):
        from tabetai.commands.arguments import parse_args
        parsed = parse_args(["recommend", "--area", "Sydney", "--occasion-id", "occasion:new_year"])
        self.assertEqual(parsed.occasion_id, ["occasion:new_year"])
        with self.assertRaises(FoodError):
            self.prepare({"occasion_ids": ["occasion:new_year"]}, occasion_id=["occasion:other"])
        with self.assertRaises(FoodError):
            prepare_context(args_for(self.root, context_mode="off", occasion_id=["occasion:new_year"]))
        with patch("sys.stderr", StringIO()), redirect_stdout(StringIO()), self.assertRaises(SystemExit):
            parse_args(["recommend", "--area", "Sydney", "--occasion-id", "New Year"])

    def test_database_failure_is_neutral_before_search_and_no_mid_slate_io(self):
        from tabetai.knowledge.db_schema import CatalogError
        with patch.object(self.repo, "context_claims", side_effect=CatalogError("fixture storage failure")):
            ranker = prepare_context(args_for(self.root), repository=self.repo,
                                     scope_resolver=verified_context_scope, as_of=AS_OF)
            self.assertIn("context_catalog_unavailable", ranker.summary()["unknowns"])
            self.assertEqual(ranker.points(row()), 0)
        ranker = prepare_context(args_for(self.root), repository=self.repo,
                                 scope_resolver=verified_context_scope, as_of=AS_OF)
        with patch.object(self.repo, "resolve_identity", side_effect=AssertionError("late SQL")):
            self.assertEqual(ranker.points(row()), 2)
            self.assertEqual(ranker.points(row(area_genre="Sydney / burgers")), 0)


    def test_actual_canonical_crosswalk_and_exact_locality(self):
        self.assertEqual(self.repo.resolve_identity("ramen", folded=False)[0]["id"], "ramen")
        self.assertFalse(self.repo.catalog.by_ref(SYDNEY))
        ranker = self.prepare(context_mode="apply")
        self.assertEqual(ranker.points(row()), 2)
        self.assertEqual(set(self.repo.asked[0][2]["region_ids"]), {SYDNEY, "place:au"})
        fit = ranker.assess(row(), {})
        self.assertEqual(fit["matches"][0]["claim_id"], "claim:demo:1")
        self.assertEqual(fit["matches"][0]["release_sha256"], DIGEST)
        self.assertEqual(fit["detail_context_delta"], 2)
        self.assertNotIn("party_size", json.dumps(fit))

    def test_unknown_empty_draft_and_named_food_fallback(self):
        self.assertIsNone(self.prepare(genre="sushi", context_mode="apply").assess(row()))
        for claims in ([], [sample_claim(review_status="draft")]):
            self.repo.rows = claims
            ranker = self.prepare(context_mode="apply")
            self.assertEqual(ranker.summary()["status"], "fallback")
            self.assertEqual(ranker.points(row()), 0)

    def test_no_extra_scoring_for_explicit_diet(self):
        ranker = self.prepare(context_mode="apply", allergy="peanut")
        self.assertIsNone(ranker.assess(row()))

    def test_shadow_does_not_change_score_or_context_cap(self):
        shadow = self.prepare(context_mode="shadow")
        self.assertEqual(shadow.points(row()), 0)
        self.assertTrue(shadow.assess(row(), {})["matches"])
        self.assertEqual(shadow.assess(row(), {})["detail_context_delta"], 0)
        hot = self.direct(signals=[context_signal(), context_signal(claim_id="claim:demo:2")], temp=2)
        base = context_bonus(["ramen"], hot.args)
        self.assertEqual(base, 2.5)
        self.assertEqual(hot.points(row()), 2.5)
        self.assertEqual(_score(row(), hot.args, context_points=hot.points(row())), _score(row(), hot.args))
        january = self.direct(date=MEAL_DAY)
        self.assertEqual(context_bonus(["ramen"], january.args), 1.5)
        self.assertEqual(january.points(row()), 2)
        self.assertEqual(january.assess(row(), {})["detail_context_delta"], 0.5)

    def test_exact_scope_not_query_or_name(self):
        ranker = self.direct()
        for bad in (row(city="Melbourne"), row(city="Sydney Burger"),
                    row(city=None, area=None),
                    row(city=None, area="Sydney, Melbourne"),
                    row(city=None, area="Surry Hills"),
                    {**row(), "_branch_locality": [
                        *locality(1)["_branch_locality"], *locality(1, "Melbourne")["_branch_locality"]
                    ]}):
            with self.subTest(bad=bad):
                self.assertIsNone(ranker.assess(bad))
        self.assertIsNone(ranker.assess(row(), locality(1, "Melbourne")))
        self.assertIsNone(ranker.assess({**row(city=None), "city": "Sydney", "address": "Sydney, NSW"}))
        self.assertEqual(ranker.points(row(city="雪梨")), 2)
        self.assertEqual(verified_context_scope("Ginza", "JP"), "place:jp:_:tokyo")
        self.assertEqual(verified_context_scope("Tokyo", "JP"), "place:jp:_:tokyo")
        self.assertEqual(verified_context_scope("東京", "JP"), "place:jp:_:tokyo")
        for label in ("Tainan", "台南", "臺南", "台南市", "臺南市"):
            self.assertEqual(verified_context_scope(label, "TW"), "place:tw:_:tainan", label)
        self.assertEqual(verified_context_scope("台北", "TW"), "place:tw:_:taipei")
        self.assertEqual(verified_context_scope("Los Angeles", "US"), "place:us:ca:los-angeles")
        self.assertEqual(verified_context_scope("洛杉磯", "US"), "place:us:ca:los-angeles")

        self.assertIsNone(verified_context_scope("台南美食", "TW"))

        self.assertEqual(verified_context_scope("Paris, Texas", "US"), "place:us:tx:paris")
        self.assertEqual(verified_context_scope("Paris", "FR"), "place:fr:_:paris")
        self.assertIsNone(verified_context_scope("Portland", "US"))

    def test_exact_label_and_branch_only(self):
        ranker = self.direct()
        self.assertIsNone(ranker.assess(row(area_genre="Sydney / ramen-style cuisine")))
        self.assertIsNone(ranker.assess(row(area_genre="Sydney / burgers", name="Ramen Restaurant")))
        self.assertIsNone(ranker.assess(row(), {"id": "different"}))
        self.assertIsNone(ranker.assess(row(), {"_enrich_failed": True}))
        self.assertIsNone(ranker.assess(row(), {"link_status": "unverified"}))
        self.assertIsNone(ranker.assess(row(), {"provider": "other"}))
        self.assertIsNone(ranker.assess(row(category_unclear=True)))

    def test_actual_menu_evidence_without_guessed_selected_offer(self):
        ranker = self.direct()
        listing = row(area_genre="Sydney / burgers")
        info = {"id": "1", "provider": "opentable", "menu": [menu_item("ramen")]}
        self.assertEqual(ranker.assess(listing, info)["matches"][0]["basis"], "provider_menu_item")
        self.assertEqual(ranker.assess(listing, info, {"name": "ramen", "source": "menu_fallback"})["matches"][0]["basis"],
                         "selected_menu_item")
        for bad in ({"menu_hints_only": True}, {"menu_source": "popular_dishes"},
                    {"menu": [{"name": "ramen", "source": "delivery"}]},
                    {"menu": [{"name": "ramen", "sold_out": True}]},
                    {"menu_provider": "different_source"}):
            self.assertIsNone(ranker.assess(listing, {**info, **bad}))
        self.assertIsNone(ranker.assess(listing, {}, {"name": "ramen", "source": "menu_fallback"}))
        self.assertIsNone(self.direct(meal="dinner").assess(listing, {"lunch_menu": info["menu"]}))

    def test_access_context_is_evidence_not_points(self):
        ranker = self.direct(signals=[context_signal(channel="access")])
        self.assertEqual(ranker.points(row()), 0)
        data = ranker.assess(row(), {})
        self.assertEqual(data["matches"][0]["basis"], "provider_format")
        self.assertEqual(data["detail_context_delta"], 0)
        self.assertEqual(ranker.summary()["status"], "reviewed_no_change")

    def test_dated_unknown_and_closed_do_not_boost(self):
        ranker = self.direct(date=MEAL_DAY, time="19:00")
        self.assertIsNone(ranker.assess(row()))
        self.assertIsNone(ranker.assess(row(hours="Fri 11:00 - 14:00")))
        self.assertEqual(ranker.points(row(available_times=["19:00"])), 2)

    def test_sidecar_constraints_fail_before_search(self):
        for changes in ({"restriction_ids": ["restriction:no_raw"]}, {"max_wait_minutes": 10},
                        {"rejected_entity_ids": ["dish_family:ramen"]}):
            with self.subTest(changes=changes), self.assertRaises(FoodError):
                self.prepare(changes, context_mode="apply")
        with self.assertRaises(FoodError):
            self.prepare(people=3)
        with self.assertRaises(FoodError):
            self.prepare({"meal_at":"2027-01-15T08:00:00Z"})
        with self.assertRaises(FoodError):
            self.prepare({"meal_period":"breakfast"}, time="19:00")
        with self.assertRaises(FoodError):
            self.prepare(context_precipitation_mm=3)
        with self.assertRaises(FoodError):
            prepare_context(args_for(self.root, context_weather_area="Sydney"))

    def test_weather_requires_same_explicit_locality_and_time(self):
        self.repo.rows = [sample_claim()]
        self.repo.rows[0].claim["scope"]["conditions"] = [{"intent_path":"/weather/temperature_c","operator":"gte","value":30}]
        weather = {"target_at": AS_OF, "observed_at": AS_OF, "basis":"observation",
                   "temperature_c":32, "humidity_percent":80, "source_id":"source:weather-private-fixture"}
        changes = {"weather":weather, "meal_at":AS_OF}
        timed = {"date":MEAL_DAY, "time":"11:00", "context_mode":"apply"}
        for area in (None, "Melbourne", "Sydney Burger", "place:au:vic:melbourne"):
            self.assertFalse(self.prepare(changes, context_weather_area=area, **timed).signals)
        ranker = self.prepare(changes, context_weather_area="Sydney", **timed)
        self.assertEqual(len(ranker.signals), 1)
        self.assertEqual(self.prepare(changes, context_weather_area=SYDNEY, **timed).signals, ranker.signals)
        fit = ranker.assess(row(available_times=["11:00"]))
        self.assertTrue(fit)
        self.assertNotIn("weather-private-fixture", json.dumps(fit))
        self.assertIsNone(ranker.assess(row(city="Melbourne", available_times=["11:00"])))

    def test_legacy_evaluator_refuses_repository_before_provider(self):
        from tabetai.application.food.evaluation import evaluate
        with self.assertRaises(FoodError) as caught:
            evaluate(self.repo, {}, catalog=Mock(), as_of=AS_OF)
        self.assertEqual(caught.exception.payload["error"], "corpus_missing")
        out = StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["food", "evaluate", "--corpus",
                      str(Path(__file__).resolve().parents[1] / "src/tabetai/knowledge/food.db"),
                      "--allow-draft", "--plan", str(self.root / "missing.json"), "--out-dir", str(self.root / "legacy")])
        self.assertIn("corpus_missing", out.getvalue())
        self.assertIn("recommend --meal-context", out.getvalue())


class CountingCatalog:
    def __init__(self):
        self.searches, self.details = [], []

    def search(self, query):
        self.searches.append(query)
        return [row(n, rating=(3.8 if n != 1 else 3.81),
                    area_genre="Sydney / " + ("ramen" if n != 1 else "sushi")) for n in range(1, 6)]

    def enrich(self, place, locale, **kw):
        self.details.append(place["id"])
        return {"online_booking": False}


class IntegratedRecommendationTest(TestCase):
    def test_same_pipeline_shadow_cards_and_bounded_apply(self):
        repo = FixtureRepository([sample_claim()])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = raw_context(root / "fixture.json", party_size=2)
            orders, scores, cards, counts = {}, {}, {}, {}
            for mode in ("ordinary", "shadow", "apply"):
                directory = root / mode
                args = args_for(directory, meal_context=path if mode != "ordinary" else None,
                                context_mode=mode if mode != "ordinary" else "off")
                ranker = prepare_context(args, repository=repo, scope_resolver=verified_context_scope, as_of=AS_OF)
                catalog = CountingCatalog()
                result = recommend(args, catalog=catalog, context_ranker=ranker,
                                   render_card=_render_card, write_compare=_write_compare)
                rows = result["restaurants"]
                self.assertEqual(len(rows), 5)
                self.assertEqual({r["name"] for r in rows}, {f"Fictional Venue {i}" for i in range(1,6)})
                orders[mode] = [r["name"] for r in rows]
                scores[mode] = {r["name"]: r["score"] for r in rows}
                counts[mode] = [len(catalog.searches), len(catalog.details)]
                cards[mode] = [Path(r["card_html"]).read_text() for r in rows]
                if mode == "ordinary":
                    self.assertEqual(result["context_recommendation"]["mode"], "off")
                elif mode == "shadow":
                    self.assertTrue(any("context_fit" in r for r in rows))
                else:
                    self.assertTrue(any(r.get("context_fit", {}).get("detail_context_delta") for r in rows))
                self.assertTrue(Path(result["compare_html"]).exists())
            self.assertEqual(orders["ordinary"], orders["shadow"])
            self.assertEqual(scores["ordinary"], scores["shadow"])
            self.assertEqual(cards["ordinary"], cards["shadow"])
            self.assertEqual(counts["ordinary"], counts["shadow"])
            self.assertEqual(counts["ordinary"], counts["apply"])
            self.assertTrue(all(0 <= score-scores["ordinary"][name] <= 2.001
                                for name, score in scores["apply"].items()))


    def test_cli_dispatch_uses_one_catalog_and_returns_provenance(self):
        repository = FixtureRepository([sample_claim()])
        catalog = CountingCatalog()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = raw_context(root / "fixture.json", party_size=2)
            output = StringIO()
            real = prepare_context
            def context_with_fixture(args, **kw):
                return real(args, repository=repository, as_of=AS_OF, **kw)
            with patch("tabetai.application.recommendation.context.prepare_context",
                       side_effect=context_with_fixture), \
                 patch("tabetai.commands.recommendation._sources", return_value=(catalog, None)), \
                 patch("tabetai.commands.recommendation._google_facts", return_value=None), \
                 patch("tabetai.providers.learned_menu.read", return_value={}), \
                 patch("tabetai.providers.knowledge_index.start"), redirect_stdout(output):
                cli.main(["recommend", "--area", "Sydney", "--market", "AU", "--people", "2",
                          "--provider", "opentable", "--limit", "5", "--search-pages", "1", "--lang", "en",
                          "--out-dir", str(root / "cards")])
            result = json.loads(output.getvalue())
            self.assertEqual(result["context_recommendation"]["mode"], "apply")
            self.assertEqual(len(result["restaurants"]), 5)
            self.assertTrue(any(r.get("context_fit", {}).get("detail_context_delta") for r in result["restaurants"]))
            self.assertEqual((len(catalog.searches), len(catalog.details)), (1,5))


    def test_muse_combined_choice_receives_apply_only(self):
        class MockHost:
            def __init__(self):
                self.messages = []
            def publish(self, kind, data):
                self.messages.append((kind, data))
            def receive(self, kind, *unused):
                data = self.messages[-1][1]
                keys = [item["id"] for item in data["candidates"]][:data["count"]]
                return {"selection": keys, "summaries": {}, "translations": {}}

        class ShortlistCatalog(CountingCatalog):
            def enrich_shortlist(self, place, locale, **kw):
                return self.enrich(place, locale, **kw)
            def menus(self, *args):
                return {}

        repo = FixtureRepository([sample_claim()])
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = raw_context(root / "fixture.json", party_size=2)
            for mode in ("shadow", "apply"):
                with self.subTest(mode=mode):
                    args = args_for(root / mode, meal_context=path, context_mode=mode, muse_once=True,
                                    regional_alternatives=True)
                    ranker = prepare_context(args, repository=repo, scope_resolver=verified_context_scope, as_of=AS_OF)
                    host, catalog = MockHost(), ShortlistCatalog()
                    result = recommend(args, catalog=catalog, context_ranker=ranker, assist=host,
                                       render_card=_render_card, write_compare=_write_compare,
                                       selector=lambda payload: self.fail("A second selector is not required"))
                    self.assertEqual(len(result["restaurants"]), 5)
                    decision = next(message for kind,message in host.messages if kind=="decision")
                    self.assertEqual(any("context_fit" in c for c in decision["candidates"]), mode == "apply")
                    self.assertNotIn("context:demo", json.dumps(decision))
