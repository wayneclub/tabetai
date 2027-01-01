# View a restaurant's menu

Use only for a requested menu of one identified branch. Do not read menu images or PDFs during recommendations. Viewing a menu does not authorize booking.

## Read the selected menu

- Reuse the card's summary path and 1-based restaurant index. For a named restaurant, look up its exact branch first; ask only if ambiguous.
- For a selected card run:

```bash
python3 ~/workspace/custom-skills/tabelog-booking/bin/tabelog.py menu-prepare --summary <summary> --index N --lang <lang>
```

- Use returned native or validated cached menus. Read prepared assets only when a task requests them for this branch. Keep the run and request; follow its schema and source IDs.
- Read assets with Muse in printed order, at most six per batch. Do not re-download, rasterize, re-read or expand them yourself.
- Continue the same run with `menu-prepare --run <run> --continue <token>`. Give at most one progress update on a long menu.
- Send newly read original fields to `menu-save --run <run> --brief` as the printed JSON schema on stdin. Leave translations null; only the later validated translation step accepts new localized text. The program merges cached pages and text. Honor validation errors.
- If `translation_required`, use only `translation_pending` fields, language and context. Preserve qualifiers. Submit `{id: value}` via `menu-save --run <run> --translations --brief`: use a translated string, `{"text": original, "status": "preserved"}` only when deliberately retaining target-readable text or a proper name, and null if unable to translate. Do not mark untranslated text as translated.
- Repeat each returned translation batch, including native menus. If asked to restart, run `menu-prepare` for the same branch; never reuse old IDs. Show only the validated result.

## Extract exactly what the source says

- Follow the menu's reading order and actual sections. Preserve each original dish name and source page; add the name in the user's language separately. Keep meaningful descriptions, notes, serving time and channel with their rows. Set `source_locale` from established source text or labeling; use null when uncertain or mixed.
- Record each amount as displayed, with currency only when established by the source. Keep sizes, sets, add-ons, choices, regular/discount, starting and market prices, tax and per-person qualifiers distinct. Never turn a range, unknown or omitted price into a single amount.
- Read legends and symbols as printed before assigning a note to a dish. Include explicit spicy, vegetarian, ingredients, allergen or preparation notes only when they are attached to the dish by the menu. Do not convert silence or a symbol you cannot identify into a safety claim.
- Label `description_source` values `ai_mate_desc` and `recommend_reasons` as provider-generated; never treat them as restaurant-stated dietary claims.
- Distinguish a source's sold-out or unavailable marker from unknown availability. Preserve the source's original wording when a label or mark is uncertain.
- Read neighboring columns and rows separately. Do not pair an ambiguous price, symbol or note with a name. Keep unreadable fields unknown, retain partial rows when useful and mark the source incomplete when pages or entries cannot be read.
- Do not merge conflicting prices or variants across dine-in, delivery, pickup, different menu books or providers. Remove exact repeated evidence only when it refers to the same source row.

## Show the result

Show saved native and visual items separately by source and section, with originals, returned translations (including options and notes), and exact displayed prices. Label `menu_freshness: unconfirmed` prices as prior, not current. Label untranslated fields when `localization_complete` is false, separately from missing sources or pages. Link sources. Prepared-page coverage does not establish full inventory. If images are unavailable, show native rows and links, not guessed items. Confirm significant dietary restrictions with the restaurant.
