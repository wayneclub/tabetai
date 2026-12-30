"""A card shows only photos from the pages that the restaurant keeps itself, never one from a review."""
from unittest import TestCase

from tabetai.application.integration.combined import completed
from tabetai.domain.values import by_guest, restaurant_photos
from tabetai.providers.adapters import catchtable, kakao, openrice, tabelog
from tabetai.providers.adapters.review_list import ReviewList

IMAGES = "https://tblg.k-img.com"
PAGE = f"""
<li><img alt="x" class="p-main-photos__slider-image" width="660" src="{IMAGES}/resize/660x370c/restaurant/images/Rvw/1/aa.jpg?token=1&amp;api=v2" /></li>
<li><img alt="x" class="p-main-photos__slider-image" width="660" src="{IMAGES}/resize/660x370c/restaurant/images/Rvw/1/bb.jpg?token=2&amp;api=v2" /></li>
<div class="rstdtl-top-kodawari__photo"><img alt="y" src="{IMAGES}/restaurant/images/Rvw/2/320x320_square_{"c" * 32}.jpg" /></div>
<p class="rstdtl-top-postphoto__photo"><a><img src="{IMAGES}/restaurant/images/Rvw/3/640x640_rect_{"d" * 32}.jpg"></a></p>
<p class="rstdtl-rvw__photo"><img src="{IMAGES}/restaurant/images/Rvw/4/640x640_rect_{"e" * 32}.jpg"></p>"""


class OwnPhotosTest(TestCase):
    def test_tabelog_uses_the_top_of_the_page_and_the_story_not_what_guests_posted(self):
        self.assertEqual(tabelog.shop_photos(PAGE), [
            f"{IMAGES}/resize/660x370c/restaurant/images/Rvw/1/aa.jpg?token=1&api=v2",
            f"{IMAGES}/resize/660x370c/restaurant/images/Rvw/1/bb.jpg?token=2&api=v2",
            f"{IMAGES}/restaurant/images/Rvw/2/320x320_square_{'c' * 32}.jpg"])
        self.assertEqual(tabelog.shop_photos(PAGE[PAGE.index("postphoto") - 20:]), [])

    def test_a_review_photo_is_known_by_its_address_even_inside_a_resized_copy(self):
        for url in ("https://pup-review-phinf.pstatic.net/a.jpg", "https://t1.kakaocdn.net/local/kakaomapPhoto/review/a",
                    "https://search.pstatic.net/common/?type=w560&src=https%3A%2F%2Fpup-review-phinf.pstatic.net%2Fa.jpg",
                    "https://img1.kakaocdn.net/thumb/R400x0/?fname=http%3A%2F%2Ft1.kakaocdn.net%2Flocal%2FkakaomapPhoto%2Freview%2Fa",
                    "https://ugc-images.catchtable.co.kr/rv/a.jpg"):
            self.assertTrue(by_guest(url), url)
        for url in ("https://ldb-phinf.pstatic.net/a.jpg", "https://ugc-images.catchtable.co.kr/shop/manager/images/a.jpg", None):
            self.assertFalse(by_guest(url), url)

    def test_no_field_of_a_record_lets_one_through(self):
        guest, own = "https://pup-review-phinf.pstatic.net/{}.jpg", "https://ldb-phinf.pstatic.net/{}.jpg"
        info = {"hero_photo_url": guest.format(1), "hero_photo_urls": [guest.format(2), own.format(2)],
                "additional_photo_urls": [guest.format(3), own.format(3)], "food_photo_urls": [own.format(4)]}
        self.assertEqual(restaurant_photos(info, own.format(1)), [own.format(n) for n in (2, 3, 1)])  # the cover follows
        self.assertEqual(restaurant_photos({}, guest.format(1)), [])

    def test_the_cover_of_a_list_follows_the_official_photos(self):
        page = {"proven": True, "photo_urls": ["https://resizer.otstatic.com/v4/photos/1-1"]}
        for row in ({"photo_url": "https://s3-media0.fl.yelpcdn.com/bphoto/a/258s.jpg"},
                    ReviewList().enrich_shortlist({"photo_url": "https://dynamic-media-cdn.tripadvisor.com/a.jpg"})):
            self.assertEqual(restaurant_photos(completed(row, []), row["photo_url"]), [row["photo_url"]])
            self.assertEqual(restaurant_photos(completed(row, [page]), row["photo_url"]), [*page["photo_urls"], row["photo_url"]])

    def test_platforms_that_mix_them_leave_the_guests_out(self):
        own = "https://ugc-images.catchtable.co.kr/shop/manager/images/a.jpg"
        self.assertEqual(catchtable._photos({"images": [own], "shopImageList": {"reviewImages": [own.replace("a.jpg", "b.jpg")]}}), [own])
        panel = {"photos": {"photos": [{"url": "https://t1.kakaocdn.net/place/a.jpg"},
                                       {"url": "https://t1.kakaocdn.net/place/b.jpg", "type": "BLOG", "review_id": 1}]}}
        self.assertEqual(kakao._photos_from_panel(panel), ["https://t1.kakaocdn.net/place/a.jpg"])
        self.assertIsNone(openrice._cover({"photos": [{"url": "https://static7.orstatic.com/userphoto3/photo/a.jpg"}]}))
