"""Google Maps as a list of places, in any country. Read-only discovery and linked dining availability."""
import re
from concurrent.futures import ThreadPoolExecutor, wait

from tabetai.providers.transport.web import read_until
from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.review_distribution import NATIVE_HISTOGRAM, native_histogram, preferred_histogram
from tabetai.domain.market_food import BUNDLED, listing_matcher, matches_label, place_words, search_word
from tabetai.domain.venue import distance_m
from tabetai.domain.google_place import card_size, feature_id, linked_place
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.clients import google_places as client, google_reserve
from tabetai.providers.menu_evidence import observation
from tabetai.providers import opentable_links
from tabetai.providers.adapters import list_workflow, resy
from tabetai.providers.geography.places import area_point
from tabetai.providers.transport.cooldown import optional

EXTRAS_S = 8.0  # for reviews, price and photo together. Usually 4 s for seven places; the list has the rest
_READERS = {"tw": "zh-TW", "cn": "zh-CN", "kr": "ko", "th": "th", "en": "en"}  # by the locales of the lists


# Kinds of shops that sell goods and serve no meal. Google answers "yum cha" with a tea merchant.
_GOODS = {"Tea store", "Grocery store", "Supermarket", "Convenience store", "Cosmetics store", "Clothing store",
          "Clothing Shop", "Souvenir store", "Gift shop", "Museum", "Tourist attraction", "茶葉店", "茶叶店", "雜貨店", "杂货店",
          "超級市場", "超级市场", "超市", "便利店", "便利商店"}


def _row(place, area=None, matches=None):
    # "Sushi restaurant" names a cuisine that the food catalog knows as "Sushi".
    kinds = [kind.removesuffix(" restaurant") for kind in place.get("kinds") or []]
    # Only a requested meal service may use a later label. Preserve primary cuisine rules.
    if matches and len(kinds) > 3 and not matches({"genres": kinds[:3]}):
        hit = next((kind for kind in kinds[3:] if matches({"cuisine": kind})), None)
        if hit:
            kinds = [*kinds[:2], hit]
    site = place.get("site")
    # Where Google sends guests to book. It names the page of exactly this restaurant.
    pages = [site, *place.get("booking", ())]
    booking = {f"{name}_url": link for name, adapter in (
        ("opentable", opentable_links),
        ("resy", resy),
        ("google_reserve", google_reserve),
    ) if (link := next(filter(None, map(adapter.booking_link, pages)), None))}
    return {
        "provider": "google_maps", "id": place["place_id"], "provider_id": f"google_maps:{place['place_id']}",
        "name": place["name"], "url": place["url"], "rating": place["rating"], "reviews": place["reviews"],
        **({"histogram": place["histogram"]} if place.get("histogram") else {}),
        NATIVE_HISTOGRAM: place.get(NATIVE_HISTOGRAM) or native_histogram(place.get("histogram"), place.get("reviews")),
        "address": place["address"], "telephone": place["telephone"],
        "geo": {"lat": place["lat"], "lng": place["lng"]},
        "cuisine": ", ".join(kinds[:3]) or None,
        # Extra labels are for card evidence only. Keep discovery and ranking on the primary labels.
        **({"_map_categories": kinds[3:]} if len(kinds) > 3 else {}),
        "area_genre": f"{area} / {', '.join(kinds[:3])}" if area and kinds else area, "official_url": resy.booking_link(site) or (re.split(r"%20|\s", site)[0] if site else None),  # a Resy link may hold an old date
        **({"dated_hours": place["dated_hours"]} if place.get("dated_hours") else {}),
        **{key: place[key] for key in ("hours", "some_hours") if place.get(key)},
        **({"price_text": place["price_range"]} if place.get("price_range") else {}),
        "time_zone": place.get("time_zone"), "description": place.get("about"),
        **({"amenities": place["amenities"]} if place.get("amenities") else {}),
        **booking,
    }


def _spoken(market):
    # A shop keeps the name it has at home. English is the fallback that Google fills best elsewhere.
    return {"lang": "ja" if market == "JP" else "en", "country": market.lower()}


# A second list is useful only for tested local food queries. Require the
# requested food on every additional listing, even if Maps ranks it first.
_FOOD_QUERIES = {
    ("TW", "beef_noodle_soup"): "牛肉麵專賣店",
    ("TW", "bubble_tea"): "珍珠奶茶專賣店",
    ("TW", "popcorn_chicken"): "鹹酥雞",
    ("US", "milkshake"): "milkshake shop",
    ("US", "buffalo_wings"): "Buffalo wings {area}",
    ("CA", "poutine"): "poutine shop",
    ("AU", "brunch"): "brunch restaurants {area}",
    ("ES", "tapas"): "tapas {area}",
}


# Keep Maps spellings separate from the aliases used to classify a restaurant.
_SUSHI = {market: term for term, markets in (
    ('寿司', 'JP CN'),
    ('壽司', 'TW HK MO'),
    ('초밥', 'KR'),
    ('ซูชิ', 'TH'),
    ('سوشي', 'SA AE BH KW OM QA JO LB MA EG TN DZ'),
    ('סושי', 'IL'),
    ('суши', 'BY BG KZ KG UZ MK'),
    ('სუში', 'GE'),
    ('սուշի', 'AM'),
    ('σούσι', 'GR CY'),
    ('suşi', 'TR AZ'),
    ('suši', 'SI LV'),
    ('суші', 'UA'),
    ('সুশি', 'BD'),
    ('सुशी', 'IN'),
    ('सुशी', 'NP'),
    ('ဆူရှီ', 'MM'),
    ('ស៊ូស៊ី', 'KH'),
    ('ຊູຊິ', 'LA'),
) for market in markets.split()}


def _sushi_query(query):
    term = query.keyword or query.genre
    return (term and not query.dish and not (query.keyword and query.genre)
            and BUNDLED.route_query(term, query.market) == "sushi")


# Where Google knows no such food it answers with places of other countries. Wide enough for a whole region.
_FARTHEST_M = 300_000


class GoogleMapsCatalog:
    """A place is found by position, because words alone find an area and not its restaurants."""

    def __init__(self, find=client.search, read=client.place, reviews=client.reviews):
        self._find, self._read, self._reviews = find, read, reviews
        self._reader = None
        self._center = None

    def branch_menu(self, row, market):
        from tabetai.providers.official_menu import read_site
        return read_site(row, market=market)

    def linked_dining(self, row, day, clock, people, market, deadline):
        """Only the dining code supplied for this Maps place can identify its inventory."""
        link = google_reserve.booking_link(row.get("google_reserve_url"))
        if not link or row.get("provider") != "google_maps":
            return None
        with read_until(deadline):
            result = google_reserve.availability(link, date=day, time=clock, party_size=people,
                                                 timezone=row.get("time_zone"), country=(market or "us").lower())
        if (result.get("availability_status") != "available" or not result.get("timezone")
                or result.get("party_size_matched") is not True or result.get("selected_party_size") != people
                or result.get("date") != day):
            return None
        times = sorted({s["time"] for s in result["slots"] if s.get("date") == day
                        and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", s.get("time") or "")})
        if times:
            return times, result["url"]

    def speak(self, lang):
        """Read reviews in the guest's language. A list's `locale` is only tw or en, and tw by default."""
        self._reader = lang

    def _food_list(self, rows, query, near, template, matches, service, key):
        target = min(query.limit, 5)
        if sum(map(matches, rows[:target])) < target and not query.vacancy_date:
            extra, _ = optional(lambda: self._find(template.format(area=query.area), near,
                                                   **_spoken(query.market)), [])
            seen = {row["id"] for row in rows}
            for place in extra:
                distance = distance_m(near, place)
                if distance is None or distance > 5000 or place["place_id"] in seen:
                    continue
                # A radius around lower Manhattan also covers New Jersey.
                if (query.market == "US" and query.area.casefold() in {"new york", "nyc", "紐約", "纽约"}
                        and ", NJ " in (place.get("address") or "")):
                    continue
                row = _row(place, query.area, service)
                if evidence := observation(row, query.market, key):
                    row["food_match"] = evidence
                if matches(row) and (not query.min_rating or (row["rating"] or 0) >= query.min_rating):
                    seen.add(row["id"])
                    rows.append(row)
        if not query.sort:
            rows.sort(key=lambda row: not matches(row))
        return rows

    def search(self, query: SearchQuery, more: str = "") -> list[dict]:
        """Places for the asked food. `more` is said beside it, such as the platform that they should book on."""
        if not query.area:
            raise ValueError("Google Maps needs an area.")
        japan, spoken = query.market == "JP", _spoken(query.market)
        near = area_point(query.area) if japan else None
        if not near:
            places = self._find(query.area, **spoken)
            if not places:
                raise ValueError(f"Google Maps does not know the area {query.area!r}.")
            near = {"lat": places[0]["lat"], "lng": places[0]["lng"]}
        cuisine = search_word(query.genre, query.market)
        words = query.keyword or (query.dish[0] if query.dish else None) or cuisine or ("レストラン" if japan else "restaurant")
        if not more and _sushi_query(query):
            words = _SUSHI.get(query.market, search_word("sushi", query.market))
            self._center = (query.market, query.area, near)
        words = place_words(words)
        words, local = f"{words} {more}".strip(), client.SHOP_NAMES.get(query.market)
        with ThreadPoolExecutor(max_workers=1) as pool:
            # The kinds of food are read in English. A second list has the names that the shops use themselves.
            named = pool.submit(optional, lambda: self._find(words, near, lang=local, country=spoken["country"]), []) if local else None
            places = self._find(words, near, **spoken)
            here = [place for place in places if (distance_m(near, place) or 0) <= _FARTHEST_M]
            if len(here) < len(places):
                # The words alone reached another country. With the area beside them Google stays there.
                again, _ = optional(lambda: self._find(f"{words} {query.area}", near, **spoken), [])
                seen = {place["place_id"] for place in here}
                here += [place for place in again or [] if place["place_id"] not in seen
                         and (distance_m(near, place) or 0) <= _FARTHEST_M]
            places = here
            at_home = {place["place_id"]: place for place in named.result()[0] or []} if named else {}
        term = query.keyword or query.genre
        template = service = key = None
        if term and not (more or query.dish or (query.keyword and query.genre)):
            key = BUNDLED.route_query(term, query.market)
            template = _FOOD_QUERIES.get((query.market, key))
            if template:
                matches = listing_matcher(term, query.market)
                if key == "brunch" and query.keyword:
                    service = matches
        if key != "bubble_tea":
            places = [place for place in places if not place.get("kinds") or set(place["kinds"]) - _GOODS]
        rows = [_row({**place, **{key: at_home[place["place_id"]][key] for key in ("name", "address", "url")
                                 if at_home.get(place["place_id"], {}).get(key)}}, query.area, service) for place in places]
        if query.genre and not query.keyword:
            for row in rows:
                row["genre_listed"] = True
                # Google also answers "sushi" with a poke bar. One of its first labels has to say it.
                labels = row["cuisine"] or ""
                if cuisine.casefold() in labels.casefold() or (
                    not japan and any(matches_label(query.genre, label) for label in labels.split(", "))
                ):
                    row["word_listed"] = True
        rows = [r for r in rows if not (query.min_rating and r["rating"] and r["rating"] < query.min_rating)]
        if key:
            for row in rows:
                if evidence := observation(row, query.market, key):
                    row["food_match"] = evidence
        if template:
            rows = self._food_list(rows, query, near, template, matches, service, key)
        if not query.sort and not query.vacancy_date:
            rows.sort(key=lambda r: (r.get("food_match") or {}).get("basis") not in
                      {"item", "section", "delivery_item", "option"})
        for row in rows if local else ():
            if not (at_home.get(row["id"]) or {}).get("address"):
                row["speaks"] = {"lang": local, "country": spoken["country"]}
        return list_workflow.ranked(rows, query)[:query.limit]

    def expand_food(self, query, deadline):
        """Reuse the location of this exact search and issue one alternate list request."""
        center = self._center
        if not query.area or not _sushi_query(query):
            return []
        first = _SUSHI.get(query.market, search_word("sushi", query.market))
        template = "sushi restaurant" if first.casefold() == "sushi" else "sushi"
        matches = listing_matcher("sushi", query.market)
        if not matches or query.sort or query.vacancy_date:
            return []
        with read_until(deadline):
            if center and center[:2] == (query.market, query.area):
                near = center[2]
            else:
                # Shared listings bypass search(). Resolve the requested area inside the same budget.
                areas = self._find(query.area, **_spoken(query.market))
                if not areas:
                    return []
                near = {"lat": areas[0]["lat"], "lng": areas[0]["lng"]}
            rows = self._food_list([], query, near, template, matches, None, "sushi")
        for row in rows:
            if query.genre:
                row.update(genre_listed=True, word_listed=True)
        return rows[:query.limit]

    def listing(self, query: SearchQuery) -> list[dict]:
        """Use the same geographic search when a local catalog leads."""
        return self.search(query)

    def search_page(self, query: SearchQuery):
        """Everything Google gives for one search. It has no second page."""
        return (self.search(query) if query.start_page == 1 else []), False

    def detail(self, url: str, locale: str = "tw") -> dict:
        pid = linked_place(url)
        if not pid:
            raise ValueError("Not a Google Maps link of one place.")
        place = self._read(pid, lang="en", country="us")
        if place and place.get("place_id") == pid and (place.get("time_zone") == "Asia/Tokyo"):
            place = self._read(pid, **_spoken("JP"))
        if not place or place.get("place_id") != pid:
            raise ValueError("Google Maps gave no facts for this place.")
        return _row(place)

    def enrich(self, venue: dict, locale: str = "tw", **_) -> dict:
        """The list already holds all that this platform has."""
        return dict(venue) if venue.get("name") else self.detail(venue["url"], locale)

    def enrich_shortlist(self, venue: dict, locale: str = "tw", **_) -> dict:
        """The facts, what guests wrote and paid, and a photo. Without these the place still stands."""
        info = self.enrich(venue, locale)
        pool = ThreadPoolExecutor(max_workers=3)
        # Only the page of one place has the price and the photo. A list has neither.
        page = pool.submit(optional, lambda: self._read(info["id"], lang="en", country="us"), None)
        said = pool.submit(optional, lambda: self._reviews(
            feature_id(info["id"]), lang=self._reader or _READERS.get(locale, "en"), sort="relevant", include_meta=False), {})
        # The list named it in English only. Its neighbours, and the driver, know the name on the door.
        door = pool.submit(optional, lambda: self._read(info["id"], **info["speaks"]), None) if info.get("speaks") else None
        wait([page, said, *([door] if door else [])], timeout=EXTRAS_S)
        pool.shutdown(wait=False, cancel_futures=True)
        facts, found = ((job.result()[0] if job.done() and not job.cancelled() else None) or {} for job in (page, said))
        if (door and door.done() and not door.cancelled() and not door.exception()
                and (there := door.result()[0]) and there.get("place_id") == info["id"]):
            info["address"] = there.get("address") or info.get("address")
            if there.get("name") and there["name"] != info["name"]:
                info["venue_alias"] = there["name"]
        # Kept apart from `price_text` and the photos, because a booking page knows both better.
        if facts.get("place_id") == info["id"]:
            if facts.get("histogram"):
                info["histogram"] = facts["histogram"]
            observed = facts.get(NATIVE_HISTOGRAM) or native_histogram(facts.get("histogram"), facts.get("reviews"))
            info[NATIVE_HISTOGRAM] = preferred_histogram(observed, info.get(NATIVE_HISTOGRAM))
            if facts.get("kinds"):
                info["_detail_categories"] = facts["kinds"]
            if not info.get("google_reserve_url"):
                for url in facts.get("booking") or ():
                    if link := google_reserve.booking_link(url):
                        info["google_reserve_url"] = link
                        break
        else:
            state = ("unverified_branch" if facts else "cancelled" if page.cancelled() else
                     "pending" if not page.done() else "failed")
            info[NATIVE_HISTOGRAM] = preferred_histogram(
                native_histogram(None,None,state=state), info.get(NATIVE_HISTOGRAM))
        info["guest_price_text"] = facts.get("price_range")
        info["map_photo_urls"] = [card_size(url) for url in facts.get("photos") or []][:5]
        info["map_covers"] = [card_size(url) for url in facts.get("covers") or []]
        if audit := audit_reviews(found.get("items") or []):
            info["review_integrity"] = {"google_maps": audit}
        info["reviews_recent"] = [
            {"rating": item["rating"], "excerpt": item["text"][:400], "date": (item.get("published_at") or "")[:10]}
            for item in found.get("items", ()) if item.get("text")][:5]
        return info

    def menus(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        # Maps exposes no verified own menu inventory. Only an exact official
        # branch can supply rows, via the explicit selected-menu action.
        return {"menu": [], "menu_status": "unavailable", "menu_scope": "no_menu_reader"}

    def selected_menu(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        data = {**venue, **(info or {})}
        return self.branch_menu(data, data.get("market")) or self.menus(venue, locale, info)

    def gallery(self, venue: dict, locale: str = "tw", **_) -> dict:
        return {"provider": "google_maps", "url": venue["url"], "photos": [], "count": 0}


def create_catalog():
    return GoogleMapsCatalog()
