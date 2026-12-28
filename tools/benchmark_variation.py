"""Paired synthetic ranking and transfer checks. Never sends restaurant or user data."""
import json
import random
import statistics
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tabetai.application.host.media import embed_images
from tabetai.domain.discovery_rank import variation


def compare():
    for scenario in ("clustered", "mixed", "fixed", "sparse"):
        samples = {mode: [] for mode in ("shipped", "off", "bounded")}
        for seed in range(100):
            rng = random.Random(seed)
            rows = []
            for i in range(40):
                style = rng.choice(("soup", "grill", "seafood", "bakery", "deli"))
                if scenario == "clustered" and i < 5:
                    style = "grill"
                if scenario == "sparse" and i % 2:
                    style = None
                rows.append(dict(branch_id=str(i), name=f"shop{i}", score=95-i*.45+rng.random()*.4,
                                 tier=int(i >= 30), style=style, area_genre=f"city / {style or ''}",
                                 reputation={"source":rng.choice("abc")}))
            rng.shuffle(rows)
            for mode, group in samples.items():
                start = time.perf_counter()
                result = variation(rows, lambda r:r, lambda r:r["score"], lambda r:r["tier"], 5,
                                   fixed={"style"} if scenario == "fixed" else (), mode=mode)[:5]
                elapsed = (time.perf_counter() - start)*1000
                assert result[0]["branch_id"] == "0" and not any(r["tier"] for r in result)
                group.append((len({r["style"] for r in result if r["style"]}),
                              statistics.mean(r["score"] for r in result), elapsed))
        for mode, group in samples.items():
            kinds, scores, latency = zip(*group)
            print(scenario, mode, "styles", round(statistics.mean(kinds), 2), "score",
                  round(statistics.mean(scores), 2), "p95_ms", round(sorted(latency)[94], 3))


def transfer():
    for photos in (0, 1, 5):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary, compare = root / "summary.json", root / "compare.html"
            cards = []
            for i in range(5):
                card = root / f"{i}.html"
                card.write_text(f"<p>Shop {i}</p>" + "".join(
                    f'<img src="https://tblg.k-img.com/640x640_rect_{i}_{j}">' for j in range(5)))
                cards.append({"card_html": str(card)})
            compare.write_text("".join(f'<img src="https://tblg.k-img.com/640x640_rect_{i}_0">' for i in range(5)))
            summary.write_text(json.dumps(dict(restaurants=cards, compare_html=str(compare))))
            def image(url):
                size = 12000 if "320x320" in url else 45000
                return b"\xff\xd8\xff" + bytes(size - 5) + b"\xff\xd9"
            result = embed_images(summary, fetch_image=image, photos=photos)
            assert result["source_bytes"] == {0: 0, 1: 60000, 5: 1125000}[photos]
            print("photos", photos, "upstream", result["source_bytes"], result["delivery_metrics"])


def replay():
    """Apply private qualification after reading opaque IDs from either path."""
    data = json.load(sys.stdin)
    def rank(branches):
        items = []
        for branch, listings in branches:
            if branch.endswith("7"):
                continue
            items.append(dict(name=branch, branch_id=branch, area_genre="city / Soup",
                              reputation={"source": min(listings)[0]}, score=sum(map(ord, branch)) % 97))
        ranked = variation(items, lambda r:r, lambda r:r["score"], lambda r:0, 5, mode="shipped")
        return [r["branch_id"] for r in ranked]
    live, warm = rank(data["live"]), rank(data["warm"])
    assert live[:5] == warm[:5] and set(live) == set(warm)
    print("replay qualified", len(warm), "top five identical", live[:5] == warm[:5])


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        replay()
    else:
        compare()
        transfer()
