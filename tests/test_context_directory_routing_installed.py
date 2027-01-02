"""Installed US route and bounded-directory dispatch, with offline fictional responses."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]


def exercise(bundle, root):
    import io
    from contextlib import ExitStack, redirect_stdout
    from types import SimpleNamespace as NS
    from unittest.mock import patch
    from urllib.error import HTTPError
    from datetime import datetime, timezone
    sys.path.insert(0, str(bundle / "lib"))
    from tabetai import cli
    from tabetai.providers import registry
    from tabetai.providers.adapters import google_maps, opentable
    from tabetai.providers.transport.cooldown import Cooldown

    assert Path(cli.__file__).resolve().is_relative_to(bundle / "lib")
    area = "Los Angeles"
    target = "claim:regional:us:p8-pumpkin-pie-thanksgiving"
    center = {"lat": 34.05, "lng": -118.24}
    venue = {"restaurantId": 101657, "name": "Fixture Cafe", "address": {
        "line1": "100 Fictional Street", "city": area, "state": "CA", "country": "US"
    }, "coordinates": {"latitude": 34.051, "longitude": -118.241}, "primaryCuisine": {"name": "American"}, "statistics": {
        "reviews": {"allTimeTextReviewCount": 310, "ratings": {"overall": {"rating": 4.6}}}}}
    native_profile = '<script id="primary-window-vars">'+json.dumps({"windowVariables": {
        "__INITIAL_STATE__": {"restaurantProfile": {"restaurant": venue}}}})+'</script>'
    args = ["recommend", "--area", area, "--market", "US", "--people", "2", "--lang", "en",
            "--occasion-id", "occasion:us_thanksgiving", "--context-direction", target,
            "--search-pages", "1", "--with-compare", "--limit", "3"]
    summary = {}
    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            moment = datetime(2027, 1, 3, tzinfo=timezone.utc)
            return moment.astimezone(tz) if tz else moment.replace(tzinfo=None)

    for case in ("flexible", "fixed_maps", "no_flex", "explicit_minimum", "secondary_paused", "primary_refused",
                 "detail_refused"):
        out = root / case
        out.mkdir()
        terms, profiles, escaped = [], [], []
        def forbid(*args, **kwargs):
            escaped.append(True)
            raise AssertionError("Unexpected network operation")
        def listing(adapter, variables, host):
            term = variables["originalTerm"]
            terms.append(term)
            return {"data": {"restaurantSearchV2": {"searchResults": {
                "restaurants": [venue] if term == area else []}}}}
        def profile(url, *args, **kwargs):
            profiles.append(url)
            if case == "detail_refused":
                raise HTTPError(url, 403, "Fixture refusal", None, None)
            return url, native_profile
        def places(term, *args, **kwargs):
            return [center] if term == area else []
        with ExitStack() as stack:
            mock = stack.enter_context
            mock(patch.dict(os.environ, {"TABETAI_CACHE_DIR": str(out / "cache"),
                                         "TABETAI_PAUSE_DIR": str(out / "pause")}))
            # Keep source selection, registry eligibility, sidecar gathering, native catalog parsers,
            # detail verification and the public CLI intact. No real network or reservations.
            for operation in ("socket.socket.connect", "socket.getaddrinfo", "urllib.request.urlopen"):
                mock(patch(operation, side_effect=forbid))
            for name in registry.route("US", "discover").direct:
                if name not in ("google_maps", "opentable"):
                    mock(patch.object(registry.resolve(name).module, "create_catalog",
                                      side_effect=lambda: NS(listing=lambda q: [])))
            mock(patch.object(google_maps, "create_catalog",
                              side_effect=lambda: google_maps.GoogleMapsCatalog(find=places)))
            mock(patch.object(opentable, "_area_center", return_value=center))
            mock(patch.object(opentable.OpenTableCatalog, "_listing_payload", listing))
            mock(patch.object(opentable.browser_http, "get_session", return_value=NS(fetch_text=profile)))
            mock(patch("tabetai.providers.shared_pool.start", return_value=None))
            mock(patch("tabetai.providers.learned_menu.read", return_value={}))
            mock(patch("tabetai.application.food.context_guidance.now_utc", return_value="2027-01-03T00:00:00Z"))
            mock(patch("datetime.datetime", FixtureClock))
            if case == "secondary_paused":
                Cooldown("opentable").start(90)
            if case == "primary_refused":
                Cooldown("google_maps").refuse()
            command = args + ([] if case == "no_flex" else ["--context-flexible"])
            if case == "fixed_maps":
                command += ["--provider", "google_maps"]
            if case == "explicit_minimum":
                command += ["--min-rating", "4.9"]
            with redirect_stdout(io.StringIO()) as stdout:
                try:
                    cli.main(command + ["--out-dir", str(out)])
                except SystemExit as exc:
                    raise RuntimeError(stdout.getvalue()) from exc
            assert not escaped, "Unmocked network operation"
            result = json.loads(stdout.getvalue())
            summary[case] = {"fallback": result["discovery"].get("context_fallback"),
                             "ranked": len(result["restaurants"]),
                             "leads": [r["name"] for r in result.get("context_alternatives", [])],
                             "terms": terms, "profiles": len(profiles), "pick": bool(result.get("pick"))}
    return summary


class DefaultContextDirectoryTest(TestCase):
    def test_installed_route_preserves_source_health_constraints_and_ranking(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / "bundle"
            subprocess.run([sys.executable, str(ROOT / "tools/build_muse_bundle.py"), str(bundle)],
                           cwd=root, check=True, capture_output=True)
            env = {**os.environ, "HOME": str(root), "TABETAI_NO_CACHE": "1", "TABETAI_GOOGLE": "0",
                   "TABETAI_UPDATE_CHECK": "0", "TABETAI_STATS": "0"}
            result = subprocess.run([sys.executable, "-B", "-I", __file__, str(bundle), str(root)],
                                    cwd=root, env=env, text=True, capture_output=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            data = json.loads(result.stdout)
        self.assertTrue(all(v["ranked"] == 0 and not v["pick"] for v in data.values()))
        yes = data["flexible"]
        self.assertEqual(yes["leads"], ["Fixture Cafe"])
        self.assertEqual(yes["terms"].count("Los Angeles"), 1)
        self.assertEqual(yes["profiles"], 1)
        self.assertEqual({key: yes["fallback"][key] for key in (
            "primary_provider", "directory_provider", "source_selection", "directory_calls", "detail_checks", "accepted")},
            dict(primary_provider="google_maps", directory_provider="opentable", source_selection="connected_discovery",
                 directory_calls=1, detail_checks=1, accepted=1))
        self.assertEqual(data["explicit_minimum"]["fallback"]["excluded"], {"request_gate_failed": 1})
        self.assertFalse(data["explicit_minimum"]["leads"])
        refusal = data["detail_refused"]
        self.assertEqual(refusal["leads"], [])
        self.assertEqual(refusal["fallback"]["status"], "source_unavailable")
        self.assertEqual(refusal["terms"].count("Los Angeles"), 1)
        self.assertEqual(refusal["profiles"], 1)
        self.assertIsNone(data["no_flex"]["fallback"])
        for case in ("secondary_paused", "primary_refused", "fixed_maps", "no_flex"):
            self.assertEqual(data[case]["terms"].count("Los Angeles"), 0)
            self.assertEqual(data[case]["profiles"], 0)
            self.assertEqual(data[case]["leads"], [])
        self.assertEqual(data["fixed_maps"]["fallback"]["status"], "unsupported_provider")
        for case, source in (("primary_refused", "google_maps"), ("secondary_paused", "opentable")):
            self.assertEqual(data[case]["fallback"]["status"], "source_unavailable")
            self.assertEqual(data[case]["fallback"]["blocked_provider"], source)


if __name__ == "__main__":
    print(json.dumps(exercise(Path(sys.argv[1]), Path(sys.argv[2]))))
