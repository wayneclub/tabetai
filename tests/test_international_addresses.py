"""The same door through listing deduplication, partner matching and Maps."""
from unittest import TestCase

from tabetai.application.integration.combined import distinct
from tabetai.application.integration.venue_lookup import confirmed_match
from tabetai.domain.google_place import match_place
from tabetai.domain.venue_data import combine
from tabetai.domain.venue import same_place, same_listing

# Synthetic source spellings, without coordinates or telephone numbers.
CASES = [
    ("TW", "ifoodie", "inline", "臺北市中山區松江路１２號 ３樓", "台北市中山區松江路12號3樓"),
    ("KR", "naver", "kakao", "서울특별시 중구 명동길 11-2 2층", "서울 중구 명동길 11-2 2층"),
    ("HK", "openrice", "eatigo", "Shop 12, 88 Harbour Road, Hong Kong", "Shop 12, 88 Harbour Rd, Hong Kong"),
    ("SG", "chope", "grab_dineout", "42 Orchard Road #02-17, Singapore", "42 Orchard Rd, #02-17 Singapore"),
    ("TH", "wongnai", "hungry_hub", "12/3 ถนนสีลม กรุงเทพ", "12/3 ถนนสีลม, กรุงเทพ"),
    ("ID", "grab_dineout", "chope", "Jl. Merdeka No. 42, Jakarta", "Jalan Merdeka 42 Jakarta"),
    ("MY", "eatigo", "grab_dineout", "12 Jalan Merah, Kuala Lumpur", "12 Jl Merah Kuala Lumpur"),
    ("VN", "tripadvisor", "grab_dineout", "42 Đường Hoa, Hà Nội", "42 đường Hoa Hà Nội"),
    ("PH", "grab_dineout", "tripadvisor", "18 Green Street, Manila", "18 Green St., Manila"),
    ("US", "yelp", "opentable", "205 E Houston St, New York", "205 East Houston Street, New York"),
    ("AU", "opentable", "tripadvisor", "21 Rose Street, Sydney", "21 Rose St Sydney"),
    ("GB", "opentable", "tripadvisor", "13 Market Road, London", "13 Market Rd. London"),
    ("FR", "tripadvisor", "opentable", "15 Rue Bleue, Paris", "15 rue Bleue Paris"),
]


class AddressTest(TestCase):
    def test_city_and_number_with_a_full_name_across_all_three_paths(self):
        for market, first, second, a, b in CASES:
            with self.subTest(market=market):
                one = dict(name="Example Kitchen", market=market, provider=first, address=a, url="a")
                two = dict(one, provider=second, address=b, url="b")
                self.assertIs(same_place(one, two), True)
                self.assertIn(second, combine(one, [two])["sources"])
                self.assertEqual(len(distinct([(one, {}), (two, {})])), 1)
                self.assertIs(confirmed_match(one, [two], None, "en", identity_limit=0), two)
                place = dict(two, provider="google_maps", lat=1, lng=2)
                self.assertEqual(match_place(one, [place])[0], "found")
                self.assertIsNot(same_place(one, dict(two, name="Other Kitchen")), True)
                self.assertIsNot(same_place(one, dict(two, market="JP")), True)

    def test_shared_pin_and_phone_cannot_override_another_unit(self):
        for market, _, _, address, _ in CASES:
            with self.subTest(market=market):
                row = dict(name="Example", url="a", market=market, address=address, geo={"lat": 1, "lng": 2},
                           telephone="+1 212 555 0101")
                other = dict(row, address=address.translate(str.maketrans("1１", "99")))
                if address == other["address"]:
                    other["address"] = address.replace("2", "9")
                self.assertFalse(same_listing(row, other))
                self.assertNotIn("b", combine(dict(row, provider="a"), [dict(other, provider="b", proven=True)])["sources"])
                self.assertNotEqual(match_place(row, [dict(other, lat=1, lng=2)])[0], "found")

    def test_a_shared_building_needs_the_same_unit_and_shop(self):
        a = dict(name="Blue Cafe", provider="chope", market="SG", address="18 Orchard Rd #01-02, Singapore")
        b = dict(a, provider="eatigo", address="18 Orchard Road #01-03, Singapore")
        self.assertIs(same_place(a, b), False)
        self.assertIsNot(same_place(a, dict(b, address="18 Orchard Rd, Singapore")), True)
        self.assertIsNot(same_place(a, dict(b, name="Red Cafe", address=a["address"])), True)
        self.assertIsNot(same_place(dict(a, telephone="+65 6123 4567"),
                                    dict(b, address=a["address"], telephone="6123 4568")), True)

    def test_only_a_locality_or_shared_building_is_not_a_match(self):
        for address in ("Singapore 123456", "Central Mall", "Taipei", "New York"):
            row = dict(name="Sample", address=address)
            self.assertIsNone(same_place(row, row))

class SecondaryMarketsTest(TestCase):
    def test_secondary_areas(self):
        from tabetai.providers.adapters.tripadvisor import TripadvisorCatalog
        from tabetai.providers.markets import route
        for market, city in zip("CA ES IT CN MY ID PH VN".split(),
                                ("Toronto", "Barcelona", "Rome", "北京", "Kuala Lumpur", "Jakarta", "Manila", "Hà Nội")):
            self.assertIn("tripadvisor", route(market, "discover").direct)
            self.assertTrue(TripadvisorCatalog.supports_area(market, city))
            self.assertFalse(TripadvisorCatalog.supports_area(market, "Unrelated Town"))

    def test_middle_descriptor_requires_contact_address_and_pin(self):
        target = dict(name="Sample Coffee West", address="12 West Lane", telephone="0400 000 000",
                      geo={"lat": -33.86, "lng": 151.2})
        other = dict(target, name="Sample Coffee Roasters West", telephone="+61 400 000 000")
        self.assertIs(same_place(target, other), True)
        for delta in (dict(telephone=None), dict(address="14 West Lane"), dict(name="Sample Coffee Roasters East"),
                      dict(geo=None), dict(address="12 West Lane, Unit 4")):
            self.assertIsNot(same_place(target, {**other, **delta}), True)

    def test_joint_brand_requires_both_names_and_the_same_door(self):
        place = dict(name="春日 & 月光", address="中環大道123號", telephone="22223333",
                     geo={"lat": 22.30, "lng": 114.16})
        candidate = dict(place, name="春日X月光", address="123 Main Road")
        self.assertTrue(same_place(place, candidate))
        self.assertIsNot(same_place(place, dict(candidate, address="124 Main Road")), True)
        self.assertIsNot(same_place(place, dict(candidate, name="春日X日光")), True)
