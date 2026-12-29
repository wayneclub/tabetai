"""Market-specific search aliases must not silently expand menu evidence or Pool keys."""
from unittest import TestCase
from unittest.mock import patch

from tabetai.domain.market_food import BUNDLED, market_genre, search_word
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.openrice import OpenRiceCatalog
from tabetai.providers.adapters.wongnai import WongnaiCatalog
from tabetai.domain.market_places import PLACES, aliases
from tabetai.providers import shared_pool
from tabetai.providers.clients import ifoodie, korean_query, openrice, wongnai


class MarketIdentityTest(TestCase):
    def test_query_only_and_local_names(self):
        self.assertEqual(search_word("sushi", "TH"), "ซูชิ")
        self.assertEqual(search_word("noodles", "KR"), "국수")
        self.assertEqual(wongnai.cuisine_query("泰式炒河粉"), "ผัดไทย")
        self.assertEqual(wongnai.cuisine_query("sushi"), "sushi")
        self.assertEqual(ifoodie.cuisine_query("beef_noodle_soup"), "牛肉麵")
        self.assertEqual(korean_query.cuisine_query("라면"), "라면")
        self.assertEqual(korean_query.cuisine_query("ramen"), "라멘")
        self.assertEqual(korean_query.cuisine_query("bbq"), "고기구이")
        self.assertNotEqual(BUNDLED.index.get("bbq"), "korean_bbq")
        self.assertEqual(openrice.cuisine_query("飲茶"), "飲茶")
        self.assertEqual(openrice.cuisine_query("yum cha"), "yum cha")

    def test_genre_ids_do_not_cost_an_extra_list_request(self):
        self.assertEqual(market_genre("อาหารทะเล", "TH"), "seafood")
        self.assertEqual(market_genre("店家_招牌", "TW"), "店家_招牌")
        with patch.object(wongnai, "list_restaurants", return_value={}) as fetch:
            WongnaiCatalog().search(SearchQuery(area="Bangkok", genre="pad_thai", pages=1))
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(fetch.call_args.kwargs["query"], "pad_thai")
        with patch.object(openrice, "search", return_value={}) as fetch:
            OpenRiceCatalog().search(SearchQuery(area="Hong Kong", genre="dimsum", pages=1))
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(fetch.call_args.kwargs["what"], "點心")

    def test_exact_public_keys_and_local_districts(self):
        for market in PLACES:
            self.assertTrue(aliases(market))
        self.assertEqual(shared_pool._AREAS["KR"]["首爾"], "seoul")
        self.assertNotIn("gangnam", shared_pool._AREAS["KR"])
        self.assertNotIn("seoul station", shared_pool._AREAS["KR"])
        self.assertEqual(ifoodie.resolve_place("New Taipei 板橋區"), ("新北市", "板橋區"))
        self.assertEqual(ifoodie.resolve_place("三重區"), ("新北市", "三重區"))
        self.assertEqual(ifoodie.resolve_place("Taipei Xinyi"), ("台北市", "信義區"))
        self.assertEqual(ifoodie.resolve_place("Taipeian"), (None, None))
        self.assertEqual(openrice.place_query("香港 湾仔"), "灣仔")
        self.assertEqual(openrice.place_query("旺角"), "旺角")
        self.assertEqual(wongnai.area_query("曼谷 Thonglo"), (1, "Thonglo"))
