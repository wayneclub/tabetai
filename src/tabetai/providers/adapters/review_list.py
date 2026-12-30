"""Shared card preparation for public review catalogs without seat inventory."""
from urllib.parse import urlsplit


class ReviewList:
    def candidates(self, rows, query, hosts):
        result = []
        for row in rows:
            link = row.get("url") or ""
            url = urlsplit(link)
            if url.scheme != "https" or url.netloc not in hosts or not self.restaurant_id(link):
                raise ValueError("Invalid public restaurant URL")
            tags = [v for v in row.get("categories") or [] if isinstance(v, str) and v.strip()]
            result.append(dict(row, area_genre=f"{query.area} / {', '.join(tags)}",
                               cuisine=next(iter(tags), None), market=query.market))
        return result

    def enrich_shortlist(self, venue, locale="tw", *, on_photos=None, **_):
        # Reuse facts from the list. Fetching detail and reviews for every
        # candidate would turn a bounded page read into dozens of requests.
        images = [venue["photo_url"]] if venue.get("photo_url") else []
        if on_photos:
            on_photos(images)
        # `_detail_deferred`: the pages of the few places shown are read later.
        return dict(venue, _detail_deferred=True, hero_photo_urls=images, rating=venue.get("source_rating", venue.get("rating")),
                    reviews=venue.get("source_reviews", venue.get("reviews")))

    enrich_for_ranking = enrich_shortlist
