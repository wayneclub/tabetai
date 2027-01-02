"""Closed cards show one rating. The list on the recommendation card names every platform and says when Tabelog has none."""

from argparse import Namespace
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase

from tabetai.domain.values import no_rating_yet
from tabetai.presentation.muse.compare import _write_compare
from tabetai.presentation.muse.options import pick_options
from tabetai.presentation.muse.recommendation import _render_card

NAMES = {"ikyu": "一休.com", "hotpepper": "Hot Pepper"}
ARGS = Namespace(lang="en", date=None, time=None, people=None, budget=None)
MISSING = "Tabelog rating not found"

TABELOG = {"provider": "tabelog", "rating": 3.7, "reviews": 230}
BOTH = {**TABELOG, "also_on": [{"provider": "ikyu", "url": "https://i.example/", "rating": 4.5, "reviews": 30}]}
SELLER = {"provider": "ikyu", "unrated": True, "source_rating": 4.7, "source_reviews": 41}
LINKED = {"provider": "tabelog", "rating": None, "also_on": BOTH["also_on"]}
FOUND_LATER = {**SELLER, "also_on": [{"provider": "tabelog", "url": "https://t.example/", "rating": 3.6, "reviews": 120}]}
NONE = {"provider": "hotpepper", "unrated": True}
GOOGLE = {"rating": 4.4, "reviews": 812, "url": "https://maps.example/"}
NOT_YET = "No Tabelog rating yet"


def words(html):
    html = re.sub(r"<style>.*?</style>|<svg.*?</svg>|<script>.*?</script>", "", html, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


class CardRatingsTest(TestCase):
    def cards(self, row, **page):
        row = {"rank": 1, "name": "Shop", "url": "https://shop.example/", **row}
        with TemporaryDirectory() as tmp:
            path, _ = _write_compare({"restaurants": [row]}, tmp, ARGS, provider_names=NAMES)
            compared = Path(path).read_text(encoding="utf-8")
        for photo in (None, "https://p.example/a.jpg"):
            info = {**({"photos": [photo]} if photo else {}), **({"google": row["google"]} if "google" in row else {}), **page}
            yield words(_render_card(1, {**row, "hero_photo_url": photo}, info, None, ARGS, "", provider_names=NAMES))
        yield words(compared)

    def closed_and_open(self, row):
        *recommended, compared = self.cards(row)
        self.assertNotIn("Ratings by platform", compared)
        for card in recommended:
            closed, found, opened = card.partition("Ratings by platform")
            self.assertTrue(found)
            yield closed, opened

    def test_the_closed_card_shows_tabelog_alone(self):
        for closed, opened in self.closed_and_open({**BOTH, "google": GOOGLE}):
            self.assertIn("Rating 3.70 Reviews 200+", closed)
            for name in ("Tabelog", "一休.com", "Google"):
                self.assertNotIn(name, closed)
            self.assertTrue(opened.startswith(" (3) Show Hide Tabelog 3.70 230 reviews 一休.com 4.50 30 reviews Google 4.40 812 reviews"), opened)

    def test_a_place_abroad_shows_googles_rating_and_never_names_tabelog(self):
        abroad = {"provider": "google_maps", "rating": 4.8, "reviews": 868}
        for row in (abroad, {**abroad, "google": {**GOOGLE, "rating": 4.8, "reviews": 868}}):
            for card in self.cards(row):
                self.assertIn("Google 4.80", card)
                self.assertNotIn("Tabelog", card)
                self.assertNotIn("Ratings by platform", card)
        for card in self.cards({**abroad, "rating": None, "reviews": None}):
            self.assertIn("No rating yet", card)
            self.assertNotIn("Tabelog", card)

    def test_local_catalogs_and_republished_ratings(self):
        for provider, market, label in (("openrice", "HK", "OpenRice"), ("wongnai", "TH", "Wongnai"), ("eatigo", "SG", "Eatigo"), ("hungry_hub", "TH", "Hungry Hub"), ("chope", "SG", "Chope"), ("grab_dineout", "SG", "Grab Dine Out")):
            for card in self.cards(dict(provider=provider, market=market, rating=4.5, reviews=150)):
                self.assertIn(label + " 4.50", card)
                self.assertNotIn("Tabelog", card)
        for card in self.cards(dict(provider="inline", market="TW", rating_source="google_maps",
                                    source_rating=4.5, source_reviews=150, google=GOOGLE)):
            self.assertIn("Google 4.40", card)
            self.assertNotIn("Tabelog", card)
            self.assertNotIn("Ratings by platform", card)

    def test_a_place_in_korea_shows_navers_rating_and_never_names_tabelog(self):
        korea = {"provider": "naver", "rating": 4.9, "reviews": 1740}
        for card in self.cards(korea):
            self.assertIn("Naver 4.90", card)
            self.assertNotIn("Tabelog", card)

    def test_a_place_from_kakao_shows_kakaos_rating_and_never_names_tabelog(self):
        kakao = {"provider": "kakao", "rating": 4.6, "reviews": 129}
        for card in self.cards(kakao):
            self.assertIn("Kakao 4.60", card)
            self.assertNotIn("Tabelog", card)

    def test_a_place_from_catchtable_shows_catchtables_rating_and_never_names_tabelog(self):
        catchtable = {"provider": "catchtable", "rating": 4.7, "reviews": 88}
        for card in self.cards(catchtable):
            self.assertIn("Catchtable 4.70", card)
            self.assertNotIn("Tabelog", card)

    def test_a_place_from_yelp_shows_yelps_rating_and_never_names_tabelog(self):
        yelp = {"provider": "yelp", "rating": 4.3, "reviews": 1297}
        for card in self.cards(yelp):
            self.assertIn("Yelp 4.30", card)
            self.assertNotIn("Tabelog", card)

    def test_selected_reviews_are_not_verified_facility_labels(self):
        from tabetai.domain.signals import _review_pills
        for text in ("My honest review of the noodles", "Lovely view over the bay", "view was great"):
            self.assertEqual(_review_pills({"reviews_recent": [{"excerpt": text}]}), [], text)
        self.assertIn("View", _review_pills({"view_text": "海が見える"}))

    def test_only_one_place_is_the_cheapest(self):
        from tabetai.presentation.muse.compare import _compare_marks
        from tabetai.domain.spend import comparable_spend
        def marked(*prices, qualified=True):
            rows = []
            for i, price in enumerate(prices, 1):
                row = dict(rank=i, id=str(i), provider="tabelog", market="JP", avg_price_jpy=price,
                           budget_lunch=f"¥{price}", price_currency="JPY", price_basis="person",
                           price_meal="lunch", price_portion="meal", price_tax_basis="included",
                           price_fee_basis="none", price_observed_on="2026-12-20")
                if qualified:
                    row["comparable_spend"] = comparable_spend(row, "lunch", "JP")
                rows.append(row)
            best, _ = _compare_marks(rows)
            return [rank for rank, keys in best.items() if "cheapest" in keys]
        self.assertEqual(marked(4500, 4500, 4500, 5500), [])
        self.assertEqual(marked(4500, 3500, 5500), [2])
        self.assertEqual(marked(4500, 3500, 5500, qualified=False), [])

    def test_lone_english_and_korean_reviews_do_not_give_frequency_tags(self):
        from tabetai.domain.signals import _review_pills
        from tabetai.domain.review_topics import classify
        for text, tags in (("Delicious noodles and friendly staff", {"taste": "positive", "service": "positive"}),
                           ("The fish was not fresh.", {"freshness": "negative"}),
                           ("It isn't clean, and not very friendly", {"cleanliness": "negative", "service": "negative"}),
                           ("정말 맛있고 직원분들도 친절해요", {"taste": "positive", "service": "positive"}),
                           ("안 친절하고 맛있지 않아요", {"service": "negative", "taste": "negative"}),
                           ("웨이팅이 길어요", {"wait": "negative"})):
            self.assertEqual(classify(text), tags, text)
            self.assertEqual(_review_pills({"reviews_recent": [{"excerpt": text}]}), [], text)

    def test_whole_cards_and_comparison_share_source_sample_counts(self):
        from tabetai.domain.review_topics import summarize
        evidence = summarize("tabelog", [{"excerpt": "Friendly staff at table " + str(i)} for i in range(6)] +
                            [{"excerpt": "Slow service at table " + str(i)} for i in range(4)])
        for card in self.cards({**TABELOG, "review_topics": [evidence]}, review_topics=[evidence]):
            self.assertIn("Friendly service · Tabelog: 6/10 sampled reviews", card)
            self.assertIn("Slow service · Tabelog: 4/10 sampled reviews", card)

    def test_every_tag_has_an_icon(self):
        from tabetai.domain.signals import preferences
        from tabetai.localization.i18n import PILL_I18N
        from tabetai.presentation.muse.compare import _PILL_ICONS, _tag_icon
        tags = {*PILL_I18N, *(tag for tag, *_ in preferences._PREF_DEFS.values())}
        self.assertEqual([tag for tag in sorted(tags) if _tag_icon(tag) not in _PILL_ICONS], [])

    def test_praise_wording_counts_no_dish_abroad_but_a_dish_name_does(self):
        page = {"reviews_recent": [{"rating": 2, "excerpt": "但他們最近換了招牌拉麵的湯底"}, {"rating": 5, "excerpt": "叉燒是招牌"}]}
        row = {"rank": 1, "name": "Shop", "url": "https://shop.example/", "rating": 4.8, "reviews": 868}
        def card(provider):
            return words(_render_card(1, {**row, "provider": provider}, page, None, ARGS, "", provider_names=NAMES))
        self.assertIn("must order", card("tabelog").lower())
        from tabetai.storage.food_catalog import resolve_identity
        self.assertEqual({r["id"] for r in resolve_identity("叉燒")}, {"char_siu", "dish_variant:roast_pork"})
        for provider in ("google_maps", "yelp", "kakao", "catchtable"):
            named = re.findall(r'class="mo-top"><span>(.*?)</span>', _render_card(
                1, {**row, "provider": provider}, page, None, ARGS, "", provider_names=NAMES))
            # 叉燒 matches both a core char_siu and a distinct roast-pork
            # reference. Keep the observed name, never guess English; still
            # omit ramen mentioned only by the disappointed guest.
            self.assertEqual(named, ["叉燒"], provider)

    def test_nothing_opens_when_tabelog_is_the_only_rating(self):
        for card in self.cards(TABELOG):
            self.assertIn("3.70", card)
            self.assertNotIn("Ratings by platform", card)

    def test_another_platform_fills_in_under_its_name(self):
        for row, score, count in ((SELLER, "4.70", "41"), (LINKED, "4.50", "30"), ({**SELLER, "google": GOOGLE}, "4.70", "41")):
            for closed, opened in self.closed_and_open(row):
                self.assertIn(f"一休.com {score} Reviews {count}", closed)
                self.assertNotIn(MISSING, closed)
                self.assertTrue(opened.startswith(f" ({opened[2]}) Show Hide {MISSING} 一休.com {score} {count} reviews"), opened)

    def test_google_leads_only_when_no_platform_has_a_rating(self):
        for closed, opened in self.closed_and_open({**NONE, "google": GOOGLE}):
            self.assertIn("Google 4.40 Reviews 800+", closed)
            self.assertTrue(opened.startswith(f" (1) Show Hide {MISSING} Google 4.40 812 reviews"), opened)

    def test_a_tabelog_rating_found_later_leads(self):
        for closed, opened in self.closed_and_open(FOUND_LATER):
            self.assertIn("Rating 3.60 Reviews 100+", closed)
            self.assertIn("一休.com 4.70 41 reviews", opened)
            self.assertNotIn(MISSING, closed + opened)

    def test_no_rating_anywhere_is_said_on_the_closed_card(self):
        for card in self.cards(NONE):
            self.assertIn(MISSING, card)
            self.assertNotRegex(card, r"\d\.\d\d")
            self.assertNotIn("Ratings by platform", card)

    def test_no_rating_yet_is_said_only_when_the_tabelog_page_was_read(self):
        read, plain = {"name": "Shop"}, {"provider": "tabelog", "rating": None}
        self.assertTrue(no_rating_yet(plain, read))
        for row, info in ((plain, {}), (plain, {"_enrich_failed": True}), (plain, {**read, "rating": 3.2}), (NONE, read)):
            self.assertFalse(no_rating_yet(row, info))
        for card in self.cards({**plain, "no_rating_yet": True}, **read):
            self.assertIn(NOT_YET, card)
            self.assertNotIn(MISSING, card)

    def test_the_options_use_the_same_rating(self):
        rows = [{"rank": i, "name": str(i), **row} for i, row in enumerate((BOTH, LINKED, FOUND_LATER, NONE), 1)]
        self.assertEqual(pick_options(ARGS, rows, 0, NAMES)[:4], ["1 ★3.7", "2 一休.com ★4.5", "3 ★3.6", "4"])
