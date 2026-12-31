"""Find one restaurant the user names on every platform, however it is rated."""
import time
from dataclasses import replace
from threading import Condition, Thread

from tabetai.domain.platforms import DEFAULT
from tabetai.application.integration.combined import _state
from tabetai.domain.venue import identity_conflict, names, similar_name
from tabetai.ports.catalog import SearchQuery
from tabetai.storage.food_index import japanese_form

SHOWN = 5  # of one platform
POSSIBLE = 3
# A named shop is answered by the first platform that proves it; the rest are
# other booking pages for the same shop, not worth holding the answer for.
# Measured cold: Tabelog ~1.0-1.4 s, Hot Pepper/TableCheck ~1.5-2.0 s, Ikyu
# 3-4.7 s returning unrelated rows. So once a name is proven, give the others
# until PROVEN_S, and never wait past LATE_S; stragglers report as "late".
PROVEN_S = 1.2  # minimum wait for the other booking pages once Tabelog proves it
LATE_S = 3.0
_FIELDS = ("name", "url", "area_genre", "rating", "reviews", "source_rating", "address", "budget_lunch", "budget_dinner",
           "naver_booking_url", "naver_badges")


def find(name, area, catalogs, *, states=None, wider=None, locale="tw", market="JP", destination=None, late_s=LATE_S):
    """Places of this name by platform, and what each platform answered.

    `wider` is the prefecture: a shop is often filed under the next district. A platform that
    could not be asked proves nothing, so the answer names it."""
    query = SearchQuery(area=area, keyword=japanese_form(name) if market == "JP" else name, locale=locale, limit=10,
                        market=market, destination=destination)
    asks = [(provider, catalog, query) for provider, catalog in catalogs.items()]
    if wider and wider != area and DEFAULT in catalogs:
        asks.append((DEFAULT, catalogs[DEFAULT], replace(query, area=wider)))

    def sure_row(catalog, rows):
        return any(similar_name(label, text) for row in rows for label in names(row)
                   for text in (name, query.keyword))

    def candidate_rows(catalog, rows):
        # A translated list name only its own page can prove. Start reading
        # those pages as soon as the list lands, beside the other platforms,
        # instead of after every platform has answered.
        if not (getattr(catalog, "search_matches_names", False)
                and callable(getattr(catalog, "identity", None))):
            return []
        wanted_chars = set(name) | set(query.keyword or "")
        rows = [row for row in rows if not sure_row(catalog, [row])]
        rows.sort(key=lambda row: -len(wanted_chars & set(row.get("name") or "")))
        return rows[:POSSIBLE]

    answers = [None] * len(asks)
    proofs = {}  # (provider, url) -> proven original name, read early in parallel
    proving = set()  # urls already being read (area and wider lists overlap)
    changed = Condition()
    started = time.monotonic()

    def key_for(provider, row):
        return provider, row["url"]

    def prove(provider, catalog, row):
        try:
            evidence = catalog.identity(row, locale) or {}
        except Exception:
            return
        if (identity_conflict(row, evidence) or evidence.get("market", market) != market
                or evidence.get("provider", provider) != provider
                or (row.get("id") and evidence.get("id") and str(row["id"]) != str(evidence["id"]))):
            return
        for key in ("venue_alias", "name_ja", "name_ko", "name_zh", "name_en", "name_fr", "name_th", "name"):
            # similar_name cannot compare AFURI with AFURI 恵比寿 (one side has
            # Japanese, the other does not); a page whose name carries the
            # whole name the user gave still proves it.
            if evidence.get(key) and any(
                    similar_name(evidence[key], text)
                    or (len(text or "") >= 3 and text.casefold() in evidence[key].casefold())
                    for text in (name, query.keyword)):
                with changed:
                    proofs[key_for(provider, row)] = (key, evidence[key])
                    changed.notify_all()
                return

    def ask(index, job):
        provider, catalog, wanted = job
        try:
            rows = list(catalog.search(wanted))
            if any(r.get("market", market) != market or r.get("provider", provider) != provider for r in rows):
                raise ValueError("Listing scope mismatch")
            answer = rows, "ok"
        except (OSError, RuntimeError, ValueError) as error:
            state = _state(error)
            answer = [], "needs_area" if state == "no_area" and not area else state
        for row in candidate_rows(catalog, answer[0]):
            with changed:
                if key_for(provider, row) in proving:
                    continue
                proving.add(key_for(provider, row))
            Thread(target=prove, args=(provider, catalog, row), daemon=True).start()
        with changed:
            answers[index] = answer
            changed.notify_all()

    for index, job in enumerate(asks):
        # Daemon: a late platform cannot hold the answer (or the process) back.
        Thread(target=ask, args=(index, job), daemon=True).start()
    with changed:
        while True:
            done = [answer for answer in answers if answer is not None]
            elapsed = time.monotonic() - started
            # A keyword-matched translated name counts for the deadline: its
            # page is already being read, and waiting for Ikyu adds nothing.
            proven = bool(proofs) or any(
                sure_row(job[1], answer[0]) or candidate_rows(job[1], answer[0])
                for job, answer in zip(asks, answers) if answer)
            # Tabelog is the primary: once it has answered and a name is
            # proven, the other platforms are only extra booking pages.
            primary_done = any(job[0] == DEFAULT and answer
                               for job, answer in zip(asks, answers))
            # Fully proven (a sure Tabelog row, or a translated row whose
            # page already confirmed it): return at once, no minimum wait.
            # On a warm cache this is the whole answer in ~0.2 s.
            fully_proven = bool(proofs) or any(
                job[0] == DEFAULT and answer and sure_row(job[1], answer[0])
                for job, answer in zip(asks, answers))
            if (len(done) == len(asks) or elapsed >= late_s
                    or (fully_proven and primary_done)
                    or (proven and primary_done and elapsed >= PROVEN_S)):
                break
            wait = (PROVEN_S if proven and primary_done else late_s) - elapsed
            changed.wait(timeout=max(0.01, wait))
    answers = [answer if answer is not None else ([], "late") for answer in answers]
    places, possible, seen, sources = [], [], set(), dict(states or {})
    candidates = []  # (place, catalog): a translated list name only its own page can prove
    for (provider, catalog, wanted), (rows, state) in zip(asks, answers):
        if state == "ok" or provider not in sources:
            sources[provider] = state
        shown = 0
        for row in rows:
            if key_for(provider, row) in seen:
                continue
            seen.add(key_for(provider, row))
            sure = sure_row(catalog, [row])
            # Some sites answer an unknown word with unrelated places. Others match it but print a translated name.
            if not sure and not getattr(catalog, "search_matches_names", False):
                continue
            place = {"provider": provider, **{key: row[key] for key in _FIELDS if row.get(key) not in (None, "")}}
            if wanted.area != area:
                place["outside_area"] = True
            elif area and getattr(catalog, "names_anywhere", False):
                place["area_unchecked"] = True
            if not sure:
                possible.append(place)
                candidates.append((place, catalog))
            elif shown < SHOWN:
                shown += 1
                places.append(place)
    # A named shop must come back proven, not "possible": promote the rows
    # whose own page carries the name the user gave (Tabelog lists 銀座甕烤地瓜,
    # its page says 銀座つぼやきいも). Those pages started reading when their
    # list landed; give them a short grace past the platform deadline, then
    # unproven rows stay possible and a slow page proves nothing.
    if candidates:
        with changed:
            # With nothing proven yet, the page read is the answer, so it
            # gets the full late budget; otherwise it is only a bonus page.
            grace = LATE_S + 0.5 if not places else PROVEN_S + 1.0
            changed.wait_for(
                lambda: any(key_for(place["provider"], place) in proofs for place, _ in candidates),
                timeout=max(0.01, started + grace - time.monotonic()))
        for place, _catalog in list(candidates):
            proven_name = proofs.get(key_for(place["provider"], place))
            if proven_name:
                key, label = proven_name
                place[key if key.startswith("name_") else "venue_alias"] = label
                possible.remove(place)
                places.append(place)
    result = {"name": name, "area": area, "found": bool(places), "places": places,
              "possible": possible[:POSSIBLE], "sources": sources}
    if not places:
        silent = [provider for provider, state in sources.items() if state not in ("ok", "no_area")]
        result["next_step"] = (
            "Check `possible` first: a site may print the name in another language. " if possible else "") + (
            f"Not checked: {', '.join(silent)}. " if silent else "") + (
            "The web may know it.")
    return result
