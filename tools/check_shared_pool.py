"""Replay synthetic Worker bytes through the actual recommendation list reader."""
import os
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.application.integration.combined import OtherSources
from tabetai.commands.arguments import parse_args
from tabetai.commands.recommendation import _run_recommend
from tabetai.providers import registry, shared_pool


def replay(payload):
    args = parse_args(["recommend", "--locale", "tw", "--area", "New York", "--market", "US", "--also", "all"])
    args.provider = "google_maps"
    catalogs = {p: registry.resolve(p).module.create_catalog() for p in ("resy", "opentable", "tripadvisor")}
    for catalog in catalogs.values():
        catalog.listing = MagicMock(return_value=[])
    base = "https://fixture.throbbing-morning-8c2b.workers.dev"
    response = MagicMock(status=200)
    response.geturl.return_value = base + "/v2/pool/US/nyc/all/tw"
    response.read.return_value = payload
    with patch.dict(os.environ, TABETAI_POOL_ORIGIN=base, TABETAI_NO_CACHE="0"), patch.object(shared_pool, "urlopen") as read:
        read.return_value.__enter__.return_value = response
        class DiscoveryReady(Exception):
            pass

        def stop(main, extras, sources):
            raise DiscoveryReady(sources)

        with patch.object(registry, "beside", return_value=(catalogs, {})), patch(
                "tabetai.application.integration.combined.Routed", side_effect=stop):
            try:
                _run_recommend(args)
            except DiscoveryReady as done:
                sources = done.args[0]
        assert isinstance(sources, OtherSources)
        sources.arrived(2)
        result = sources.freeze()
        read.assert_called_once()
    for p in ("opentable", "resy"):
        assert result["slots"][p]["state"] == "shared", (p, result["slots"][p], read.call_args[0][0].full_url)
        catalogs[p].listing.assert_not_called()
    catalogs["tripadvisor"].listing.assert_called_once()
    assert result["current"] == 3 and result["nonempty"] == 2
    assert {r["provider"] for r in sources.new_places([])} == {"opentable", "resy"}
    print("D1 -> Worker -> recommendation: two shared hits, one live fallback")


if __name__ == "__main__":
    replay(sys.stdin.buffer.read())
