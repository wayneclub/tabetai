"""Korea's one partner is asked while the host decides, not after."""
import unittest
from concurrent.futures import ThreadPoolExecutor, wait
from types import SimpleNamespace

from tabetai.application.integration.combined import OtherSources
from tabetai.application.recommendation.reading import Reader
from tabetai.ports.catalog import SearchQuery


def row(name):
    return {"name": name, "url": f"https://m.place.naver.com/restaurant/{name}/home", "provider": "naver", "id": name}


class EarlyPartnerTest(unittest.TestCase):
    def read(self, market, partner, leading, rows, assist=None):
        asked = []

        def counterpart(place, *_):
            asked.append(place["name"])
            return None

        others = OtherSources({}, SearchQuery(area="x", market=market), partners={partner: SimpleNamespace(counterpart=counterpart)})
        catalog = SimpleNamespace(enrich_shortlist=lambda r, locale, **_: {"name": r["name"]})
        with ThreadPoolExecutor(2) as background, ThreadPoolExecutor(2) as seats:
            run = SimpleNamespace(
                args=SimpleNamespace(locale="tw", lang="zh-TW", muse_assist=assist, market=market, dish=None),
                catalog=catalog, others=others, google=None, prepare_photos=None, background=background, seat_pool=seats)
            plan = SimpleNamespace(shortlist=True, dishes_decide=False, menu_required=False, can_defer_menu=lambda *_: True)
            reader = Reader(run, plan, combined=bool(assist), requested_meal=None)
            reader.leading = leading
            for item in rows:
                reader.read(item)
            wait(reader.links.values(), timeout=5)
        return asked, reader

    def test_korean_leaders_are_looked_up_as_soon_as_their_page_is_read(self):
        rows = [row("A"), row("B")]
        for assist in (None, "/tmp/assist"):
            with self.subTest(assist=assist):
                asked, reader = self.read("KR", "catchtable", {rows[0]["url"]}, rows, assist)
                self.assertEqual(asked, ["A"])  # a spare costs no request until it is chosen
                self.assertEqual(set(reader.links), {rows[0]["url"]})

    def test_the_early_answer_is_not_asked_for_again(self):
        first = row("A")
        asked, reader = self.read("KR", "catchtable", {first["url"]}, [first])
        self.assertEqual(reader._run.others.matches(first, {"name": "A"}, "tw"), [])
        self.assertEqual(asked, ["A"])

    def test_countries_with_several_sellers_still_wait_for_the_choice(self):
        first = row("A")
        for market, partner in (("US", "yelp"), ("TW", "inline")):
            with self.subTest(market=market):
                self.assertEqual(self.read(market, partner, {first["url"]}, [first], "/tmp/assist")[0], [])


if __name__ == "__main__":
    unittest.main()
