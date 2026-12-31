"""Unit tests for the pure-HTTP Yelp GraphQL provider and encBizId pool."""

from __future__ import annotations

import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry
from tabetai.providers.clients import yelp
from tabetai.providers.adapters import yelp as yelp_adapter
from tabetai.providers.transport.errors import status_error

SAMPLE_ENC_ID = "AbCdEfGhIjKlMnOpQrStUv"
SAMPLE_ENC_ID_2 = "ZyXwVuTsRqPoNmLkJiHgFe"
SAMPLE_ALIAS = "sample-ramen-shibuya"
SAMPLE_CJK_ALIAS = "範例拉麵-中山區"
MENU_HTML = (Path(__file__).resolve().parent / "fixtures" / "yelp" / "menu.html").read_text(encoding="utf-8")
POPULAR_MENU = [
    {
        "data": {
            "business": {
                "encid": SAMPLE_ENC_ID,
                "alias": SAMPLE_ALIAS,
                "yelpMenu": {"url": f"https://www.yelp.com/menu/{SAMPLE_ALIAS}"},
                "externalResources": {"menu": {"url": "https://sample.example/menu"}},
            },
            "popularX": {
                "carousel": {
                    "title": "Popular Dishes",
                    "entities": [
                        {
                            "identifier": "shoyu-ramen",
                            "displayName": "Shoyu Ramen",
                            "priceString": "$14.00",
                            "primaryPhoto": {"photoUrl": {"url": "https://s3-media0.fl.yelpcdn.com/bphoto/p1/258s.jpg"}},
                        }
                    ],
                }
            },
        }
    }
]


def _fake_opener(payload, capture=None):
    def opener(request, timeout):
        if capture is not None:
            capture.append((request, timeout))
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    return opener


class YelpHelpersTest(unittest.TestCase):
    def test_is_enc_biz_id(self):
        self.assertTrue(yelp.is_enc_biz_id(SAMPLE_ENC_ID))
        self.assertTrue(yelp.is_enc_biz_id("AbCdEfGhIjKlMnOpQrS_-1"))
        self.assertFalse(yelp.is_enc_biz_id("short"))
        self.assertFalse(yelp.is_enc_biz_id(SAMPLE_ALIAS))
        self.assertFalse(yelp.is_enc_biz_id("taste-of-japan-chicago"))
        self.assertFalse(yelp.is_enc_biz_id(None))

    def test_normalize_alias(self):
        self.assertEqual(yelp.normalize_alias(SAMPLE_ALIAS), SAMPLE_ALIAS)
        self.assertEqual(yelp.normalize_alias(f"/biz/{SAMPLE_ALIAS}?osq=Ramen&start=10"), SAMPLE_ALIAS)
        self.assertEqual(
            yelp.normalize_alias("https://www.yelp.com/biz/%E7%AF%84%E4%BE%8B%E6%8B%89%E9%BA%B5-%E4%B8%AD%E5%B1%B1%E5%8D%80?start=0"),
            SAMPLE_CJK_ALIAS,
        )
        self.assertIsNone(yelp.normalize_alias("https://example.com/biz/not-yelp"))
        self.assertIsNone(yelp.normalize_alias("https://www.yelp.com/search?find_desc=ramen"))
        self.assertIsNone(yelp.normalize_alias(""))

    def test_encode_cursor(self):
        cursor = yelp.encode_cursor(20)
        decoded = json.loads(base64.b64decode(cursor).decode("utf-8"))
        self.assertEqual(decoded, {"version": 1, "type": "offset", "offset": 20})
        with self.assertRaises(ValueError):
            yelp.encode_cursor(-1)


class YelpAddressTest(unittest.TestCase):
    def line(self, city, region, code, lat, lng):
        return yelp_adapter._format_address(
            {"address": {"addressLine1": "1 Sample", "city": city, "regionCode": region, "postalCode": code}},
            {"latitude": lat, "longitude": lng})

    def test_a_european_address_has_its_code_beside_the_city(self):
        self.assertEqual(self.line("Paris", "75", "75001", 48.86, 2.35), "1 Sample, 75001 Paris")
        self.assertEqual(self.line("Milan", "MI", "20121", 45.46, 9.19), "1 Sample, 20121 Milan")
        self.assertEqual(self.line("London", "XGL", "WC2H 7BN", 51.51, -0.13), "1 Sample, London WC2H 7BN")

    def test_elsewhere_the_region_stays(self):
        self.assertEqual(self.line("Chicago", "IL", "60601", 41.88, -87.63), "1 Sample, Chicago, IL, 60601")
        self.assertEqual(self.line("Sydney", "NSW", "2000", -33.87, 151.21), "1 Sample, Sydney, NSW, 2000")


class EncBizIdPoolTest(unittest.TestCase):
    def test_put_get_persist_and_harvest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "enc_biz_ids.json"
            pool = yelp.EncBizIdPool(path)
            self.assertEqual(pool.size(), 0)
            self.assertTrue(pool.put(f"https://www.yelp.com/biz/{SAMPLE_ALIAS}", SAMPLE_ENC_ID, name="Sample Ramen"))
            self.assertEqual(pool.get(SAMPLE_ALIAS), SAMPLE_ENC_ID)
            self.assertEqual(pool.resolve(SAMPLE_ENC_ID), SAMPLE_ENC_ID)
            self.assertFalse(pool.put("invalid/path/here", SAMPLE_ENC_ID))
            self.assertFalse(pool.put(SAMPLE_ALIAS, "not-an-enc-id"))

            reloaded = yelp.EncBizIdPool(path)
            self.assertEqual(reloaded.get(SAMPLE_ALIAS), SAMPLE_ENC_ID)
            self.assertEqual(reloaded.size(), 1)

            harvested = reloaded.harvest(
                [{"data": {"businesses": [{"encid": SAMPLE_ENC_ID_2, "alias": SAMPLE_CJK_ALIAS, "name": "範例拉麵"}]}}]
            )
            self.assertEqual(harvested, 1)
            self.assertEqual(reloaded.get(SAMPLE_CJK_ALIAS), SAMPLE_ENC_ID_2)
            self.assertEqual(reloaded.size(), 2)


class YelpGraphQLTest(unittest.TestCase):
    def test_gql_batch_sets_required_headers_and_raises_on_errors(self):
        calls = []
        op = yelp._make_operation("GetBusinessHours", {"BizEncId": SAMPLE_ENC_ID})
        resp = [{"data": {"business": {"encid": SAMPLE_ENC_ID, "alias": SAMPLE_ALIAS}}}]
        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            out = yelp.gql_batch([op], opener=_fake_opener(resp, calls), pool=pool)
            self.assertEqual(out, resp)
            self.assertEqual(pool.get(SAMPLE_ALIAS), SAMPLE_ENC_ID)

            req, timeout = calls[0]
            self.assertEqual(req.full_url, yelp.GQL_URL)
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("X-apollo-operation-name"), "GetBusinessHours")
            self.assertEqual(req.get_header("Origin"), yelp.ORIGIN)
            self.assertEqual(req.get_header("Referer"), yelp.REFERER)
            self.assertEqual(req.get_header("Accept"), "*/*")
            self.assertEqual(req.get_header("Accept-encoding"), "gzip, deflate")
            self.assertEqual(req.get_header("Accept-language"), yelp._ACCEPT_LANGUAGE)
            self.assertEqual(req.get_header("Sec-ch-ua"), yelp._SEC_CH_UA)
            self.assertEqual(req.get_header("Sec-ch-ua-mobile"), "?0")
            self.assertEqual(req.get_header("Sec-ch-ua-platform"), '"macOS"')
            self.assertEqual(req.get_header("Sec-fetch-dest"), "empty")
            self.assertEqual(req.get_header("Sec-fetch-mode"), "cors")
            self.assertEqual(req.get_header("Sec-fetch-site"), "same-origin")
            self.assertEqual(req.get_header("User-agent"), yelp._USER_AGENT)
            self.assertRegex(req.get_header("X-yelp-page-trace-id"), r"^[0-9a-f]{32}$")
            self.assertIsNone(req.get_header("Cookie"))
            self.assertEqual(timeout, 20.0)

            err_resp = [{"errors": [{"message": "PersistedQueryNotFound"}]}]
            with self.assertRaises(yelp.YelpQueryError) as ctx:
                yelp.gql_batch([op], opener=_fake_opener(err_resp), pool=pool)
            self.assertIn("GetBusinessHours", str(ctx.exception))

    def test_suggest_extracts_business_alias(self):
        payload = [
            {
                "data": {
                    "searchSuggestFrontend": {
                        "prefetchSuggestions": {
                            "suggestions": [
                                {
                                    "type": "business",
                                    "title": "Sample Ramen",
                                    "subtitle": "Shibuya, TYO",
                                    "query": "Sample Ramen",
                                    "redirectUrl": f"/biz/{SAMPLE_ALIAS}",
                                },
                                {
                                    "type": "common",
                                    "title": "Ramen",
                                    "subtitle": None,
                                    "query": "Ramen",
                                    "redirectUrl": None,
                                },
                            ]
                        }
                    }
                }
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            items = yelp.suggest("Sample", "Tokyo", opener=_fake_opener(payload), pool=pool)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["alias"], SAMPLE_ALIAS)
        self.assertIsNone(items[1]["alias"])

    def test_search_businesses_reads_generic_listing(self):
        payload = [
            {
                "data": {
                    "genericBusinessSearch": {
                        "edges": [
                            {
                                "node": {
                                    "business": {
                                        "encid": SAMPLE_ENC_ID,
                                        "name": "Sample Ramen",
                                        "location": {"address": {"addressLine1": "1 Sample St", "city": "Chicago"}},
                                    }
                                }
                            },
                            {
                                "node": {
                                    "business": {
                                        "encid": SAMPLE_ENC_ID,
                                        "name": "Sample Ramen",
                                    }
                                }
                            },
                        ]
                    }
                }
            }
        ]
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            rows = yelp.search_businesses("sushi", "Chicago", first=10, opener=_fake_opener(payload, calls), pool=pool)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Sample Ramen")
        body = json.loads(calls[0][0].data.decode("utf-8"))
        self.assertEqual(body[0]["operationName"], "GetCommunityAnswerBusinessSearch")
        self.assertEqual(body[0]["variables"], {"find": "sushi", "near": "Chicago", "first": 10})
        self.assertEqual(body[0]["extensions"]["documentId"], yelp.DOCUMENTS["GetCommunityAnswerBusinessSearch"])

    def test_business_details_and_list_use_pool(self):
        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            pool.put(SAMPLE_ALIAS, SAMPLE_ENC_ID)

            detail_payload = [
                {"data": {"business": {"encid": SAMPLE_ENC_ID, "name": "Sample Ramen"}}},
                {"data": {"business": {"hours": [{"day": 0}]}}},
                {"data": {"business": {"services": []}}},
                {"data": {"business": {"notRecommendedReviewCount": 3}}},
            ]
            details = yelp.business_details(SAMPLE_ALIAS, opener=_fake_opener(detail_payload), pool=pool)
            self.assertEqual(details["encBizId"], SAMPLE_ENC_ID)
            self.assertEqual(details["jsonld"]["name"], "Sample Ramen")
            self.assertEqual(details["not_recommended"]["notRecommendedReviewCount"], 3)

            list_payload = [
                {"data": {"businesses": [{"encid": SAMPLE_ENC_ID, "alias": SAMPLE_ALIAS, "name": "Sample Ramen"}]}},
                {"data": {"businesses": [{"encid": SAMPLE_ENC_ID, "rating": 4.5}]}},
            ]
            listed = yelp.business_list([SAMPLE_ALIAS], opener=_fake_opener(list_payload), pool=pool)
            self.assertEqual(len(listed["businesses"]), 1)
            self.assertEqual(listed["map"][0]["rating"], 4.5)

            queue = [[{"data": {"business": {"encid": SAMPLE_ENC_ID}}}], detail_payload]

            def opener(req, timeout):
                return json.dumps(queue.pop(0), ensure_ascii=False).encode("utf-8")

            details = yelp.business_details("uncached-shop", opener=opener, pool=pool)
            self.assertEqual(details["encBizId"], SAMPLE_ENC_ID)
            self.assertEqual(pool.get("uncached-shop"), SAMPLE_ENC_ID)

            with self.assertRaises(KeyError):
                yelp.business_details("unknown-shop", opener=_fake_opener([{"data": {"business": None}}]), pool=pool)

    def test_all_reviews_paginates_and_deduplicates(self):
        page_1 = [
            {
                "data": {
                    "business": {
                        "encid": SAMPLE_ENC_ID,
                        "alias": SAMPLE_ALIAS,
                        "name": "Sample Ramen",
                        "rating": 4.5,
                        "reviewCount": 2,
                        "reviews": {
                            "totalCount": 2,
                            "pageInfo": {"hasNextPage": True},
                            "edges": [
                                {"node": {"encid": "r1", "rating": 5, "text": {"full": "Great"}}},
                            ],
                        },
                    }
                }
            }
        ]
        page_2 = [
            {
                "data": {
                    "business": {
                        "encid": SAMPLE_ENC_ID,
                        "alias": SAMPLE_ALIAS,
                        "name": "Sample Ramen",
                        "rating": 4.5,
                        "reviewCount": 2,
                        "reviews": {
                            "totalCount": 2,
                            "pageInfo": {"hasNextPage": False},
                            "edges": [
                                {"node": {"encid": "r1", "rating": 5, "text": {"full": "Great"}}},
                                {"node": {"encid": "r2", "rating": 4, "text": {"full": "Good"}}},
                            ],
                        },
                    }
                }
            }
        ]
        responses = [page_1, page_2]
        calls = []

        def opener(req, timeout):
            calls.append(json.loads(req.data.decode("utf-8"))[0]["variables"]["after"])
            return json.dumps(responses.pop(0)).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            out = yelp.all_reviews(SAMPLE_ENC_ID, per_page=1, opener=opener, pool=pool)
            self.assertEqual(pool.get(SAMPLE_ALIAS), SAMPLE_ENC_ID)

        self.assertEqual(out["pagesFetched"], 2)
        self.assertEqual([r["encid"] for r in out["reviews"]], ["r1", "r2"])
        self.assertEqual(calls, [yelp.encode_cursor(0), yelp.encode_cursor(1)])

    def test_resolve_enc_biz_id_uses_alias_query_and_caches(self):
        calls = []
        payload = [{"data": {"business": {"encid": SAMPLE_ENC_ID, "internalLinksV2": {"sections": []}}}}]
        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            enc_id = yelp.resolve_enc_biz_id(
                f"https://www.yelp.com/biz/{SAMPLE_ALIAS}",
                opener=_fake_opener(payload, calls),
                pool=pool,
            )
            self.assertEqual(enc_id, SAMPLE_ENC_ID)
            self.assertEqual(pool.get(SAMPLE_ALIAS), SAMPLE_ENC_ID)
            self.assertEqual(yelp.resolve_enc_biz_id(SAMPLE_ALIAS, opener=_fake_opener(payload), pool=pool), SAMPLE_ENC_ID)

        req, _timeout = calls[0]
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body[0]["operationName"], "GetBizPageInternalLinksSdui")
        self.assertEqual(body[0]["variables"], {"encBizId": SAMPLE_ALIAS})
        self.assertEqual(body[0]["extensions"]["documentId"], yelp.DOCUMENTS["GetBizPageInternalLinksSdui"])
        self.assertEqual(req.get_header("X-apollo-operation-name"), "GetBizPageInternalLinksSdui")
        self.assertEqual(req.get_header("Referer"), f"https://www.yelp.com/biz/{SAMPLE_ALIAS}")

    def test_no_third_party_import_needed(self):
        with mock.patch.dict("sys.modules", {"curl_cffi": None}):
            self.assertTrue(yelp.is_enc_biz_id(SAMPLE_ENC_ID))


class YelpAdapterAndRegistryTest(unittest.TestCase):
    def test_thumbnails_become_the_large_file(self):
        base = "https://s3-media0.fl.yelpcdn.com/bphoto/p1/"
        for name in ("90s", "258s", "ms", "l"):
            self.assertEqual(yelp_adapter._large(f"{base}{name}.jpg"), f"{base}l.jpg")
        self.assertEqual(yelp_adapter._large(f"{base}o.jpg"), f"{base}o.jpg")
        self.assertIsNone(yelp_adapter._large(None))

    def test_resolved_details_overlap_reviews_without_crossing_businesses(self):
        from threading import Barrier

        gate = Barrier(2, timeout=2)

        def details(ident, **kwargs):
            gate.wait()
            return {"encBizId": ident}

        def reviews(ident, **kwargs):
            gate.wait()
            return {"alias": SAMPLE_ALIAS, "name": "Sample"}

        with mock.patch.object(yelp, "business_details", side_effect=details), mock.patch.object(
                yelp, "all_reviews", side_effect=reviews), mock.patch.object(
                yelp, "restaurant_menu", return_value={"menu": [], "menu_status": "unavailable"}):
            self.assertEqual(yelp_adapter.create_catalog().detail(SAMPLE_ENC_ID)["encBizId"], SAMPLE_ENC_ID)
        with mock.patch.object(yelp, "business_details", return_value={"encBizId": SAMPLE_ENC_ID_2}), mock.patch.object(
                yelp, "all_reviews", return_value={}):
            with self.assertRaisesRegex(ValueError, "identity"):
                yelp_adapter.create_catalog().detail(SAMPLE_ENC_ID)

    def test_registry_resolves_yelp_and_excludes_from_jp_booking_compare(self):
        provider = registry.resolve(name="yelp")
        self.assertEqual(provider.name, "yelp")
        self.assertEqual(registry.resolve(url=f"https://www.yelp.com/biz/{SAMPLE_ALIAS}").name, "yelp")
        self.assertEqual(registry.resolve(url=f"https://m.yelp.com/biz/{SAMPLE_ALIAS}").name, "yelp")
        self.assertTrue(provider.supports("search"))
        self.assertTrue(provider.supports("detail"))
        self.assertTrue(provider.supports("card"))
        self.assertTrue(provider.supports("gallery"))
        self.assertTrue(provider.supports("recommend"))
        self.assertFalse(provider.supports("booking-check"))
        self.assertFalse(provider.supports("session-sync"))
        self.assertIn("yelp", registry.names("search"))
        self.assertIn("yelp", registry.names("recommend"))
        self.assertNotIn("yelp", registry.booking_sources("tabelog"))

    def test_adapter_search_lists_and_hydrates_businesses(self):
        search_resp = [
            {
                "data": {
                    "genericBusinessSearch": {
                        "edges": [
                            {
                                "node": {
                                    "business": {
                                        "encid": SAMPLE_ENC_ID,
                                        "name": "Sample Ramen",
                                        "location": {"address": {"addressLine1": "1 Sample St", "city": "Tokyo"}},
                                    }
                                }
                            },
                            {
                                "node": {
                                    "business": {
                                        "encid": SAMPLE_ENC_ID_2,
                                        "name": "範例拉麵",
                                        "location": {"address": {"addressLine1": "2 Sample Rd", "city": "Taipei"}},
                                    }
                                }
                            },
                        ]
                    }
                }
            }
        ]
        list_resp = [
            {
                "data": {
                    "businesses": [
                        {
                            "encid": SAMPLE_ENC_ID,
                            "alias": SAMPLE_ALIAS,
                            "name": "Sample Ramen",
                            "rating": 4.5,
                            "reviewCount": 120,
                            "priceRange": {"display": "$$"},
                            "categories": [{"title": "Ramen"}],
                        },
                        {
                            "encid": SAMPLE_ENC_ID_2,
                            "alias": SAMPLE_CJK_ALIAS,
                            "name": "範例拉麵",
                            "rating": 4.0,
                            "reviewCount": 40,
                        },
                    ]
                }
            },
            {
                "data": {
                    "businesses": [
                        {
                            "encid": SAMPLE_ENC_ID,
                            "location": {"geoCoordinate": {"latitude": 35.65, "longitude": 139.70}},
                        },
                        {"encid": SAMPLE_ENC_ID_2, "location": {"geoCoordinate": {"latitude": 25.05, "longitude": 121.52}}},
                    ]
                }
            },
        ]
        queue = [search_resp, list_resp]

        def opener(req, timeout):
            return json.dumps(queue.pop(0), ensure_ascii=False).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            catalog = yelp_adapter.YelpCatalog(pool=pool, opener=opener)
            rows = catalog.search(SearchQuery(keyword="ramen", area="Tokyo", limit=5))
            self.assertEqual(pool.get(SAMPLE_ALIAS), SAMPLE_ENC_ID)
            self.assertEqual(pool.get(SAMPLE_CJK_ALIAS), SAMPLE_ENC_ID_2)

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["provider_id"], f"yelp:{SAMPLE_ENC_ID}")
        self.assertEqual(rows[0]["rating"], 4.5)
        self.assertEqual(rows[0]["reviews"], 120)
        self.assertEqual(rows[0]["geo"], {"lat": 35.65, "lng": 139.70})
        self.assertEqual(rows[0]["url"], f"https://www.yelp.com/biz/{SAMPLE_ALIAS}")
        self.assertEqual(rows[0]["area_genre"], "Tokyo / Ramen")
        self.assertEqual(rows[1]["provider_id"], f"yelp:{SAMPLE_ENC_ID_2}")
        self.assertEqual(rows[1]["encBizId"], SAMPLE_ENC_ID_2)
        self.assertEqual(rows[1]["rating"], 4.0)

    def test_adapter_search_falls_back_to_suggestions(self):
        empty_search = [{"data": {"genericBusinessSearch": {"edges": []}}}]
        suggest_resp = [
            {
                "data": {
                    "searchSuggestFrontend": {
                        "prefetchSuggestions": {
                            "suggestions": [
                                {
                                    "type": "business",
                                    "title": "Sample Ramen",
                                    "subtitle": "Shibuya, TYO",
                                    "query": "Sample Ramen",
                                    "redirectUrl": f"/biz/{SAMPLE_ALIAS}",
                                },
                                {
                                    "type": "business",
                                    "title": "範例拉麵",
                                    "subtitle": "中山區, TPE",
                                    "query": "範例拉麵",
                                    "redirectUrl": f"/biz/{SAMPLE_CJK_ALIAS}",
                                },
                            ]
                        }
                    }
                }
            }
        ]
        list_resp = [
            {
                "data": {
                    "businesses": [
                        {
                            "encid": SAMPLE_ENC_ID,
                            "alias": SAMPLE_ALIAS,
                            "name": "Sample Ramen",
                            "rating": 4.5,
                            "reviewCount": 120,
                            "priceRange": {"display": "$$"},
                            "categories": [{"title": "Ramen"}],
                        }
                    ]
                }
            },
            {
                "data": {
                    "businesses": [
                        {
                            "encid": SAMPLE_ENC_ID,
                            "location": {"geoCoordinate": {"latitude": 35.65, "longitude": 139.70}},
                        }
                    ]
                }
            },
        ]
        resolve_resp = [{"data": {"business": {"encid": SAMPLE_ENC_ID_2}}}]
        list_resp[0]["data"]["businesses"].append(
            {
                "encid": SAMPLE_ENC_ID_2,
                "alias": SAMPLE_CJK_ALIAS,
                "name": "範例拉麵",
                "rating": 4.0,
                "reviewCount": 40,
            }
        )
        list_resp[1]["data"]["businesses"].append(
            {"encid": SAMPLE_ENC_ID_2, "location": {"geoCoordinate": {"latitude": 25.05, "longitude": 121.52}}}
        )
        queue = [empty_search, suggest_resp, resolve_resp, list_resp]

        def opener(req, timeout):
            return json.dumps(queue.pop(0), ensure_ascii=False).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            pool.put(SAMPLE_ALIAS, SAMPLE_ENC_ID)
            catalog = yelp_adapter.YelpCatalog(pool=pool, opener=opener)
            rows = catalog.search(SearchQuery(keyword="ramen", area="Tokyo", limit=5))
            self.assertEqual(pool.get(SAMPLE_CJK_ALIAS), SAMPLE_ENC_ID_2)

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["provider_id"], f"yelp:{SAMPLE_ENC_ID}")
        self.assertEqual(rows[0]["rating"], 4.5)
        self.assertEqual(rows[0]["reviews"], 120)
        self.assertEqual(rows[0]["geo"], {"lat": 35.65, "lng": 139.70})
        self.assertEqual(rows[1]["provider_id"], f"yelp:{SAMPLE_ENC_ID_2}")
        self.assertEqual(rows[1]["encBizId"], SAMPLE_ENC_ID_2)
        self.assertEqual(rows[1]["rating"], 4.0)

    def test_adapter_detail_and_gallery_normalize_fields(self):
        detail_resp = [
            {
                "data": {
                    "business": {
                        "encid": SAMPLE_ENC_ID,
                        "alias": SAMPLE_ALIAS,
                        "name": "Sample Ramen",
                        "rating": 4.5,
                        "reviewCount": 120,
                        "priceRange": {"display": "$$"},
                        "phoneNumber": {"formatted": "03-0000-1111"},
                        "categories": [{"title": "Ramen"}],
                        "location": {
                            "address": {"addressLine1": "1-2-3 Shibuya", "city": "Tokyo", "regionCode": "TYO"},
                            "geoCoordinate": {"latitude": 35.65, "longitude": 139.70},
                        },
                        "primaryPhoto": {"photoUrl": {"url": "https://s3-media0.fl.yelpcdn.com/bphoto/p1/l.jpg"}},
                        "media": {
                            "orderedMediaItems": {
                                "edges": [
                                    {"node": {"photoUrl": {"url": "https://s3-media0.fl.yelpcdn.com/bphoto/p2/l.jpg"}}}
                                ]
                            }
                        },
                    }
                }
            },
            {
                "data": {
                    "business": {
                        "encid": SAMPLE_ENC_ID,
                        "isClosed": False,
                        "operationHours": {
                            "regularHoursMergedWithSpecialHoursForCurrentWeek": [
                                {"dayIndex": 0, "hours": ["11:00 AM - 9:00 PM"], "isClosed": False}
                            ]
                        },
                    }
                }
            },
            {"data": {"business": {"services": []}}},
            {"data": {"business": {"notRecommendedReviewCount": 4}}},
        ]
        review_resp = [
            {
                "data": {
                    "business": {
                        "encid": SAMPLE_ENC_ID,
                        "alias": SAMPLE_ALIAS,
                        "name": "Sample Ramen",
                        "rating": 4.5,
                        "reviewCount": 120,
                        "reviews": {
                            "totalCount": 120,
                            "pageInfo": {"hasNextPage": False},
                            "edges": [
                                {
                                    "node": {
                                        "encid": "rev1",
                                        "rating": 5,
                                        "author": {"displayName": "Alex K.", "displayLocation": "San Francisco, CA"},
                                        "createdAt": {"localDateTimeForBusiness": "2026-10-01T12:00:00+09:00"},
                                        "text": {"full": "Rich broth and chewy noodles.", "language": "en"},
                                    }
                                }
                            ],
                        },
                    }
                }
            }
        ]
        queue = [detail_resp, review_resp, POPULAR_MENU]

        def opener(req, timeout):
            if "/menu/" in req.full_url:
                return MENU_HTML.encode("utf-8")
            return json.dumps(queue.pop(0), ensure_ascii=False).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            pool.put(SAMPLE_ALIAS, SAMPLE_ENC_ID)
            catalog = yelp_adapter.YelpCatalog(pool=pool, opener=opener)
            info = catalog.detail(f"https://www.yelp.com/biz/{SAMPLE_ALIAS}")

            gallery_resp = [
                {
                    "data": {
                        "businesses": [
                            {
                                "encid": SAMPLE_ENC_ID,
                                "media": {
                                    "scrollablePhotos": [
                                        {
                                            "encid": "p1",
                                            "photoUrl": {"url": "https://s3-media0.fl.yelpcdn.com/bphoto/p1/258s.jpg"},
                                        },
                                        {
                                            "encid": "p2",
                                            "photoUrl": {"url": "https://s3-media0.fl.yelpcdn.com/bphoto/p2/258s.jpg"},
                                        },
                                    ]
                                },
                            }
                        ]
                    }
                }
            ]
            gal = yelp_adapter.YelpCatalog(pool=pool, opener=_fake_opener(gallery_resp)).gallery({"alias": SAMPLE_ALIAS})

        self.assertEqual(info["provider"], "yelp")
        self.assertEqual(info["price_range"], "$$")
        self.assertEqual(info["telephone"], "03-0000-1111")
        self.assertEqual(info["address"], "1-2-3 Shibuya, Tokyo, TYO")
        self.assertIn("11:00 AM - 9:00 PM", info["hours"])
        self.assertEqual(len(info["reviews_recent"]), 1)
        self.assertEqual(info["reviews_recent"][0]["author"], "Alex K.")
        self.assertEqual(gal["count"], 2)
        self.assertEqual([item["name"] for item in info["menu"]], ["Shoyu Ramen", "Miso Ramen", "Steamed Rice"])
        self.assertEqual(info["menu"][0]["price"], "$14.00")
        self.assertEqual(info["menu"][2]["section"], "Sides / Rice")
        self.assertEqual(info["menu_url"], f"https://www.yelp.com.tw/menu/{SAMPLE_ALIAS}")
        self.assertEqual(info["menu_status"], "loaded")

    def test_parse_menu_html_keeps_every_section_and_item(self):
        items = yelp.parse_menu_html(MENU_HTML, base_url=f"https://www.yelp.com/menu/{SAMPLE_ALIAS}")
        self.assertEqual([item["name"] for item in items], ["Shoyu Ramen", "Miso Ramen", "Steamed Rice"])
        self.assertEqual(items[0]["url"], f"https://www.yelp.com/menu/{SAMPLE_ALIAS}/item/shoyu-ramen")
        self.assertEqual(items[1]["desc"], "White miso broth.")

    def test_menus_fall_back_to_popular_dishes_when_the_menu_page_is_missing(self):
        def opener(req, timeout):
            if "/menu/" in req.full_url:
                raise status_error(req.full_url, 403, "Yelp HTML HTTP 403")
            return json.dumps(POPULAR_MENU, ensure_ascii=False).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            pool = yelp.EncBizIdPool(Path(tmp) / "pool.json")
            pool.put(SAMPLE_ALIAS, SAMPLE_ENC_ID)
            found = yelp_adapter.YelpCatalog(pool=pool, opener=opener).menus({"alias": SAMPLE_ALIAS}, locale="en")
        self.assertEqual(found["menu_source"], "popular_dishes")
        self.assertEqual(found["menu"][0]["name"], "Shoyu Ramen")
        self.assertEqual(found["menu"][0]["price"], "$14.00")
        self.assertIsNone(found["menu_url"])
        self.assertEqual(found["official_menu_url"], "https://sample.example/menu")
        self.assertEqual(found["menu_status"], "partial")
        self.assertEqual(found["menu_scope"], "dish_hints")
        self.assertTrue(found["menu_hints_only"])


if __name__ == "__main__":
    unittest.main()

class YelpHoursTest(unittest.TestCase):
    def test_hours_batch_ten_at_a_time(self):
        ids = [f"Ab{n:020d}" for n in range(25)]
        batches = []

        def batch(ops, **_):
            keys = [op["variables"]["BizEncId"] for op in ops]
            batches.append(keys)
            return [{"data": {"business": {"operationHours": {"sample_id": key}}}} for key in keys]

        with mock.patch.object(yelp, "gql_batch", batch):
            found = yelp.business_hours(ids)
        # Parallel workers can start in any order. Check every chunk and its result mapping.
        self.assertCountEqual(batches, [ids[:10], ids[10:20], ids[20:]])
        self.assertEqual({k: v["operationHours"]["sample_id"] for k, v in found.items()}, {k: k for k in ids})

    def test_going_now_list_rows_carry_hours_and_plain_ones_do_not_ask(self):
        hits = [{"encid": SAMPLE_ENC_ID, "name": "Sample Ramen"}]
        listed = {"businesses": [{"encid": SAMPLE_ENC_ID, "alias": SAMPLE_ALIAS, "name": "Sample Ramen",
                                  "rating": 4.5, "reviewCount": 120}], "map": []}
        hours = {SAMPLE_ENC_ID: {"isClosed": False, "operationHours": {
            "regularHoursMergedWithSpecialHoursForCurrentWeek": [
                {"dayIndex": 0, "hours": ["5:00 PM - 2:00 AM"]}]}}}
        catalog = yelp_adapter.YelpCatalog()
        with mock.patch.object(yelp_adapter.client, "search_businesses", return_value=hits), \
                mock.patch.object(yelp_adapter.client, "business_list", return_value=listed), \
                mock.patch.object(yelp_adapter.client, "business_hours", return_value=hours) as asked:
            now = catalog.search(SearchQuery(area="Los Angeles", going_now=True))
            plain = catalog.search(SearchQuery(area="Los Angeles"))
        self.assertEqual(now[0]["hours"], "Mon 5:00 PM - 2:00 AM")
        self.assertIsNone(plain[0].get("hours"))
        asked.assert_called_once()

    def test_going_now_late_asks_yelp_for_late_night_places(self):
        seen = []

        def search(words, location, **_):
            seen.append(words)
            return []

        catalog = yelp_adapter.YelpCatalog()
        with mock.patch.object(yelp_adapter.client, "search_businesses", search), \
                mock.patch.object(catalog, "_suggest_search", return_value=[]):
            catalog.search(SearchQuery(area="Los Angeles", going_now=True, vacancy_time="01:00"))
            catalog.search(SearchQuery(area="Los Angeles", going_now=True, vacancy_time="19:00"))
            catalog.search(SearchQuery(area="Los Angeles", going_now=True, vacancy_time="01:00",
                                       keyword="sushi"))
            catalog.search(SearchQuery(area="Los Angeles", vacancy_time="01:00"))
        self.assertEqual(seen, ["late night", "restaurants", "sushi", "restaurants"])



class StructuredMenuReferenceTests(unittest.TestCase):
    def test_single_referenced_offer_retains_display_price(self):
        source = {"@graph": [
            {"@type": "Menu", "hasMenuItem": {"@id": "#item"}},
            {"@type": "MenuItem", "@id": "#item", "name": "Tea", "offers": {"@id": "#price"}},
            {"@type": "Offer", "@id": "#price", "price": "4.50", "priceCurrency": "USD"},
        ]}
        html = '<script type="application/ld+json">' + json.dumps(source) + '</script>'
        rows = yelp.parse_menu_html(html)
        self.assertEqual(rows[0]["price_text"], "$4.50")
        self.assertEqual(rows[0]["currency"], "USD")

    def test_menu_url_cannot_switch_origin_or_business(self):
        self.assertIsNone(yelp._localized_menu_url("https://not-yelp.example/menu/shop", "en", alias="shop"))
        self.assertIsNone(yelp._localized_menu_url("https://www.yelp.com/menu/other", "en", alias="shop"))
        self.assertEqual(yelp._localized_menu_url("https://www.yelp.com/menu/shop", "tw", alias="shop"),
                         "https://www.yelp.com.tw/menu/shop")
