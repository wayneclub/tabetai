"""Apply a single agent batch to the generated recommendation artifacts."""
import json
from pathlib import Path
from types import SimpleNamespace

from tabetai.application.host.media import card_path, card_rows, inline_files
from tabetai.localization.i18n import DEFAULT_LANG
from tabetai.localization.translate import lint_text, save_translations
from tabetai.storage.summaries import _load_summaries


def _translation_batch(path, root, summary):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    raw = raw.get("translations", raw)
    pending = root / "strings-to-translate.json"
    entries = []
    if pending.exists() or summary.get("translation", {}).get("pending"):
        entries = json.loads(pending.read_text(encoding="utf-8")).get("strings") or []
    sources = {entry["id"]: entry["source"] for entry in entries}
    mapping = {sources.get(key, key): value for key, value in raw.items()
               if isinstance(value, str) and value.strip()}
    fallbacks = {entry["source"]: entry.get("fallback") for entry in entries}
    changes = {(fallbacks.get(key) or key): value for key, value in mapping.items() if key}
    return mapping, changes, [key for key in fallbacks if key not in mapping]


def update_cards(args, *, fetch_image, edit_card, write_compare):
    """Read and write each restaurant once, then refresh only the comparison."""
    manifest = Path(args.summary).resolve()
    root = manifest.parent
    summary = json.loads(manifest.read_text(encoding="utf-8"))
    lang = args.lang or (summary.get("query") or {}).get("lang") or DEFAULT_LANG
    reviews = _load_summaries(getattr(args, "summaries", None))
    translations = getattr(args, "translations", None)
    changes, done, missing, updated = {}, [], [], 0
    if translations:
        mapping, changes, remaining = _translation_batch(translations, root, summary)
    writes = {}
    for row in card_rows(summary):
        rank = row["rank"]
        path = card_path(root, row["card_html"])
        original = path.read_text(encoding="utf-8")
        text = reviews.get(str(rank)) or reviews.get(row["name"])
        document, changed, injected = edit_card(original, changes, text, row, lang)
        updated += int(changed)
        if translations and row.get("plan") in mapping:
            row["plan_display"] = mapping[row["plan"]]
        if injected:
            row["review_summary"] = injected
            done.append(rank)
        elif getattr(args, "summaries", None):
            missing.append(rank)
        if document != original:
            writes[path] = document

    out = {}
    if translations:
        lint = [warning for value in mapping.values() for warning in lint_text(value, lang, "translation")]
        summary.setdefault("translation", {}).update(pending=len(remaining), translated=len(mapping),
                                                      lint_warnings=lint)
        out["translations"] = {"lang": lang, "translated": len(mapping), "cards_updated": updated,
                               "remaining_pending": remaining, "lint_warnings": lint,
                               "cache_written_local_overlay": save_translations(mapping, lang)}
    if getattr(args, "summaries", None):
        out.update(injected_ranks=done, missing_ranks=missing)
    # Refresh an existing comparison. Never create one as a side effect.
    if summary.get("restaurants") and (summary.get("compare_html") or (root / "compare-card.html").exists()):
        out.update(_comparison(summary, root, root, SimpleNamespace(lang=lang), write_compare, fetch_image))
    for path, document in writes.items():
        path.write_text(document, encoding="utf-8")
    manifest.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if not getattr(args, "summaries", None):
        return {**out.pop("translations"), **out}
    return out


def _comparison(summary, root, output, args, write_compare, fetch_image):
    """Keep the image policy when only the comparison was regenerated."""
    path, pick = write_compare(summary, str(output), args)
    out = {"compare_html": path, "pick": pick}
    if output == root:
        summary.update(out)
    media = summary.get("media") or {}
    if media.get("mode") == "inline":
        refresh = inline_files(root, [Path(path)], fetch_image=fetch_image)
        media["cards"] = [c for c in media["cards"] if c["card_html"] != path] + refresh["cards"]
        media["compare_refresh"] = out["compare_refresh"] = refresh
    return out


def compare(args, *, write_compare, fetch_image):
    manifest = Path(args.summary).resolve()
    root = manifest.parent
    more = getattr(args, "more", False)
    output = Path(args.out_dir).resolve() if args.out_dir else root / "more" if more else root
    summary = json.loads(manifest.read_text(encoding="utf-8"))
    # The summary records the chat language; an omitted --lang must not
    # fall back to English for a non-English conversation.
    args.lang = getattr(args, "lang", None) or (summary.get("query") or {}).get("lang") or DEFAULT_LANG
    if more:
        summary["restaurants"] = summary.get("more_restaurants")
    reviews = _load_summaries(args.summaries)
    auto = root / "review-summaries.json"
    if not reviews and auto.exists():
        reviews = _load_summaries(auto)
    rows = summary.get("restaurants") or []
    for row in rows:
        text = reviews.get(str(row["rank"])) or reviews.get(row.get("name"))
        if text and not row.get("review_summary"):
            row["review_summary"] = text
    out = _comparison(summary, root, output, args, write_compare, fetch_image)
    if output == root and not more:
        manifest.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    fields = ("rank", "name", "rating", "reviews", "price_jpy", "score")
    return {**out, "restaurants": [
        {**{key: row.get(key) for key in fields},
         **{key: row[key] for key in ("provider", "source_rating", "source_reviews") if row.get("source_rating") and row.get(key)}}
        for row in rows]}
