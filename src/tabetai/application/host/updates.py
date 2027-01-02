"""Apply a single agent batch to the generated recommendation artifacts."""
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace

from tabetai.application.host.media import card_path, card_rows, inline_files
from tabetai.domain.signals.diet import confirmation_fields
from tabetai.localization.i18n import DEFAULT_LANG
from tabetai.localization.card_text import branch_scope, from_entry
from tabetai.localization.translate import _clean_text, _echo, lint_text, save_translations
from tabetai.storage.food_knowledge import decode
from tabetai.storage.private_file import MAX_BYTES
from tabetai.storage.summaries import _load_summaries


def _batch_json(path):
    path=Path(path)
    if path.is_symlink():
        raise ValueError("Translation batch must be a regular file")
    fd=os.open(path,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0))
    with os.fdopen(fd,"rb") as handle:
        info=os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size>MAX_BYTES:
            raise ValueError("Translation batch must be a bounded regular file")
        raw=handle.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("Translation batch exceeds byte limit")
    result = decode(raw)
    if type(result) is not dict:
        raise ValueError("Expected a translation JSON object")
    return result


def _translation_batch(path, root, summary, lang):
    raw = _batch_json(path)
    if "translations" in raw:
        if set(raw) != {"translations"} or type(raw["translations"]) is not dict:
            raise ValueError("Invalid translation batch wrapper")
        raw = raw["translations"]
    pending = root / "strings-to-translate.json"
    entries = []
    if pending.exists() or summary.get("translation", {}).get("pending"):
        task = _batch_json(pending)
        if task.get("lang") not in (None, lang):
            raise ValueError("Translation batch language differs from pending task")
        entries = task.get("strings")
        if type(entries) is not list:
            raise ValueError("Invalid pending translation task")
    sources, seen = {}, set()
    for entry in entries:
        if type(entry) is not dict or not _clean_text(entry.get("id")) or not _clean_text(entry.get("source")):
            raise ValueError("Invalid pending translation entry")
        key, candidate = entry["id"], from_entry(entry)
        if key in sources or candidate in seen:
            raise ValueError("Duplicate pending translation identity")
        if candidate.branch and key!=candidate.key(lang)[:32]:
            raise ValueError("Pending translation identity changed; regenerate the cards")
        sources[key]=candidate
        seen.add(candidate)
    if not set(raw) <= sources.keys():
        raise ValueError("Translation batch contains unknown pending IDs")
    answers={}
    for key,value in raw.items():
        rendered=_clean_text(value)
        if rendered is None:
            raise ValueError("Invalid translated text")
        candidate=sources[key]
        if (candidate.renderable and not _echo(candidate.source,rendered)
                and (candidate.context!="review_title" or not candidate.source.endswith(("...","…"))
                     or rendered.endswith(("...","…")))):
            answers[key]=rendered
    return sources,answers


def update_cards(args, *, fetch_image, edit_card, edit_translation_ids, write_compare):
    """Read and write each restaurant once, then refresh only the comparison."""
    manifest = Path(args.summary).resolve()
    root = manifest.parent
    summary = json.loads(manifest.read_text(encoding="utf-8"))
    lang = args.lang or (summary.get("query") or {}).get("lang") or DEFAULT_LANG
    reviews = _load_summaries(getattr(args, "summaries", None))
    translations = getattr(args, "translations", None)
    done, missing, updated, mapping, completed = [], [], 0, {}, set()
    sources,answers = _translation_batch(translations, root, summary, lang) if translations else ({},{})
    writes,open_markers = {},set()
    for row in card_rows(summary):
        rank = row["rank"]
        path = card_path(root, row["card_html"])
        original = path.read_text(encoding="utf-8")
        text = reviews.get(str(rank)) or reviews.get(row["name"])
        branch=branch_scope(row)
        changes={key:value for key,value in answers.items() if sources[key].branch==branch}
        if translations:
            document,matched,applied,unfinished=edit_translation_ids(original,changes)
            expected={key for key,candidate in sources.items() if candidate.renderable and candidate.branch==branch}
            completed.update(matched & expected)
            open_markers.update(unfinished & expected)
            for key in applied & expected:
                mapping[sources[key]]=answers[key]
        else:
            document,matched=original,set()
        document, _, injected = edit_card(document, {}, text, row, lang)
        updated += int(document!=original)
        plan_ids={key for key,candidate in sources.items() if candidate.branch==branch
                  and candidate.context in ("course","menu_item") and candidate.source==row.get("plan")}
        if len(plan_ids)==1 and (key:=next(iter(plan_ids))) in matched and key in changes:
            row["plan_display"]=changes[key]
        if injected:
            row["review_summary"] = injected
            done.append(rank)
        elif getattr(args, "summaries", None):
            missing.append(rank)
        if document != original:
            writes[path] = document

    out = {}
    if translations:
        completed-=open_markers
        remaining=[candidate.source for key,candidate in sources.items() if key not in completed]
        lint=list(summary.get("translation",{}).get("lint_warnings") or [])
        for value in mapping.values():
            for warning in lint_text(value,lang,"translation"):
                if warning not in lint:
                    lint.append(warning)
        summary.setdefault("translation", {}).update(pending=len(remaining), translated=len(completed),
                                                      lint_warnings=lint)
        out["translations"] = {"lang": lang, "translated": len(completed), "cards_updated": updated,
                               "remaining_pending": remaining, "unapplied_ids": [key for key in sources if key not in completed],
                               "lint_warnings": lint,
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
    out = {"compare_html": path, "pick": pick, **confirmation_fields(args, summary.get("dietary_confirmation"))}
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
