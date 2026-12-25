"""Read the page of one candidate, once, whenever its place in the choice is clear enough."""

from tabetai.domain.values import card_photos
from tabetai.localization.i18n import _lang


class Reader:
    """`start` begins a read that a later `read` of the same row picks up.

    A failure is kept in `causes` and returned as `_enrich_failed`, never raised."""

    def __init__(self, run, plan, *, combined, requested_meal, details=None):
        self._run, self._plan, self._combined = run, plan, combined
        self.details = {} if details is None else details  # detail pages the host flow has started
        self.causes, self._started, self._dropped = {}, {}, set()
        self.on_photos = run.prepare_photos
        self.photos_for = lambda row: True
        # Menus on a page already in the user's language need no host translation,
        # so they load while the host decides. A meal filter needs them up front.
        # Diet evidence also comes from the menu.
        self.menus_can_wait = (
            combined
            and not requested_meal
            and not plan.menu_required
            and _lang(run.args) in {"tw": ("zh-TW", "zh-CN"), "en": ("en",)}.get(run.args.locale, ())
        )

    def start(self, row):
        if row["url"] not in self._started:
            self._started[row["url"]] = self._run.background.submit(self._read, row)

    def keep_only(self, urls):
        """Drop the reads that turned out to be needless. One under way stops after its current page."""
        for url, read in self._started.items():
            if url not in urls:
                self._dropped.add(url)
                read.cancel()

    def read(self, row):
        started = self._started.get(row["url"])
        return started.result() if started and row["url"] not in self._dropped else self._read(row)

    def _read(self, r):
        try:
            return self._load(r)
        except Exception as error:
            self.causes[r["url"]] = error
            return {"_enrich_failed": True}

    def _load(self, r):
        catalog, locale, plan = self._run.catalog, self._run.args.locale, self._plan
        if plan.shortlist:
            future = self.details.get(r["url"])
            detail = future.result() if future else None
            reuse = {"detail": detail} if detail is not None else {}
            # Only a menu shows who serves the asked dish, unless the list already said so.
            dish_open = bool(getattr(self._run.args, "dish", None)) and not r.get("dish_listed")
            wait_for_menu = self.menus_can_wait and not r.get("category_unclear") and not dish_open
            if wait_for_menu:
                reuse["defer_courses"] = True
            photos_now = self.on_photos if self.photos_for(r) else None
            info = catalog.enrich_shortlist(r, locale, on_photos=photos_now, **reuse)
            if r["url"] in self._dropped:
                return info
            if not dish_open and not info.get("_courses_deferred") and plan.can_defer_menu(r, info):
                # All online courses are already present. Do not request
                # a separate a-la-carte menu just to decorate these cards.
                info = {
                    **info,
                    "_menus_deferred": False,
                    "menu_status": "loaded",
                    "menu_scope": "online_courses",
                }
            elif not wait_for_menu:
                info = {
                    **info,
                    **catalog.menus(r, locale, info),
                    "menu_scope": "provider_menu" if info.get("_directory_only") else "courses_and_menu",
                }
            if photos_now:
                photos_now(card_photos(info, r.get("photo_url")))
            return info
        phased = getattr(catalog, "enrich_for_ranking", None)
        if callable(phased) and callable(getattr(catalog, "menus", None)):
            info = phased(r, locale)
            if info.get("_menus_deferred") and not plan.can_defer_menu(r, info):
                info = {**info, **catalog.menus(r, locale, info)}
            return info
        return catalog.enrich(r, locale, include_gallery=False)
