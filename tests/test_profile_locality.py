"""Venue identity and exact local administrative components on flexible directory reads."""
import json
import unittest
from unittest.mock import patch

from tabetai.domain.context_evidence import branch_locality
from tabetai.providers.adapters import naver, tabelog
from tabetai.providers.markets import verified_context_scope


class ProfileLocalityTest(unittest.TestCase):
    def japan(self, city="東京都中央区架空町", region="東京", *, country="JP", path="tokyo/A1301/A130101",
              node_path=None, alternative_url=None, kind="PostalAddress"):
        ident = "13012345"
        url = f"https://tabelog.com/tw/{path}/{ident}/"
        row = {"provider": "tabelog", "id": ident, "url": url, "name": "Venue"}
        node = {"@type": "Restaurant", "@id": url if node_path is None else node_path,
                "name": "Venue", "address": {"@type": kind, "streetAddress": "東京都中央区",
                "addressLocality": city, "addressRegion": region, "addressCountry": country}}
        if alternative_url is not None:
            node["url"] = alternative_url
        html = '<script type="application/ld+json">' + json.dumps(node) + '</script>'
        with patch.object(tabelog, "fetch", return_value=html) as read:
            info = tabelog.TabelogCatalog().context_lead_detail(row, "tw")
        read.assert_called_once_with(url, "tw")
        return branch_locality(row, info, verified_context_scope, "JP").regions

    def test_postal_compound_is_same_branch_locality_not_prefecture(self):
        self.assertEqual(self.japan(), {"place:jp:_:tokyo"})
        self.assertEqual(self.japan("大阪府大阪市北区架空町","大阪",path="osaka/A2701/A270101"), {"place:jp:_:osaka"})
        for fields in (
            dict(city="東京都八王子市架空町"), dict(city="東京都武蔵野市"), dict(city="八王子市"),
            dict(city="東京都東京市架空町"), dict(region="東京府"),
            dict(city="大阪府大阪市北区", region="大阪"), dict(city="東京都架空区"),
            dict(city="東京都中央区", region="大阪"), dict(city="東京都中央区", country="KR"),
            dict(city=None), dict(city="東京都中央区", region=None),
            dict(kind="Place"), dict(node_path="https://tabelog.com/tokyo/A1301/A130101/13012346/"),
            dict(alternative_url="https://example.com/tokyo/A1301/A130101/13012345/"),
            dict(node_path="https://tabelog.com/tokyo/A1301/A130999/13012345/"),
            dict(node_path="https://tabelog.com/tokyo/A1301/A130101/13012345/dtlmenu/")):
            with self.subTest(fields=fields):
                self.assertFalse(self.japan(**fields))

    def korea(self, road=None, lot=None, *, returned_id="880001", listing_area="Seoul", listing_address=None):
        row = naver._normalize_row({"id": "880001", "name": "Venue", "category": "한식",
                                    "roadAddress": listing_address}, listing_area)
        business = {"base": {"id": returned_id, "name": "Venue", "roadAddress": road, "address": lot},
                    "description": "서울특별시 중구 명동길 1", "images": {}}
        with patch.object(naver.client, "restaurant", return_value=business) as read:
            info = naver.NaverCatalog().context_lead_detail(row, "tw")
        read.assert_called_once_with("880001", locale="kr", opener=None)
        return branch_locality(row, info, verified_context_scope, "KR").regions

    def test_administrative_city_requires_a_physical_address_and_branch(self):
        self.assertEqual(self.korea("서울 중구 명동길 15", "서울특별시 중구 명동 121-3"),
                         {"place:kr:_:seoul"})
        self.assertEqual(self.korea("부산광역시 해운대구 해운대로 123", listing_area="Seoul"),
                         {"place:kr:_:busan"})
        for args in (
            dict(road="경기도 고양시 서울로 15"), dict(road="서울역 근처"), dict(road=None),
            dict(road="서울 중구 명동길"), dict(road="서울 중구 명동길 15", returned_id="880002"),
            dict(road="서울 중구 명동길 15", listing_address="부산 중구 명동길 15"),
            dict(road="서울 중구 명동길 15", listing_address="경기도 고양시 서울로 15"),
            dict(road="서울 중구 명동길 15", lot="부산 중구 명동 123"),
            dict(road="서울 중구 명동길 15", lot="서울 마포구 서교동 123"),
            dict(road="서울 중구 명동길 15", lot="경기도 고양시 서울동 123")):
            with self.subTest(args=args):
                self.assertFalse(self.korea(**args))
