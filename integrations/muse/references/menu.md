# View a restaurant's menu

Use this only when the user asks to see the menu of one identified branch. Do not open menu images or PDFs during recommendations. A menu request is not a booking request.

## Read the selected menu

- Reuse the card's printed summary path and the selected restaurant's 1-based index. If the user named a restaurant, use the usual exact branch lookup first. Ask only if multiple branches are possible.
- For a selected card run:

```bash
python3 ~/workspace/custom-skills/tabelog-booking/bin/tabelog.py menu-prepare --summary <summary> --index N --lang <lang>
```

- Use the returned native or validated cached menu when available. Read prepared images or PDF pages only when the command returns a task for this branch. Keep its run and request; follow the printed schema and source IDs.
- Open the assets with Muse's image or PDF reading capability in the printed order, at most six prepared assets in each batch. Do not re-download, rasterize, re-read or expand the batch yourself.
- When the task gives a continuation, preserve the current run and use `menu-prepare --run <run> --continue <token>`. For a long menu give only the usual one progress update.
- Send only newly read original fields using `menu-save --run <run> --brief` with the printed JSON schema on standard input. Leave translation fields null: cached pages and unchanged translations are merged by the program. Honor validation errors.
- If `translation_required`, translate only the distinct printed `translation_pending` texts, using their field, source language and context to preserve the original qualifiers. Send `{id: translated_text}` via `menu-save --run <run> --translations --brief`. Repeat with each returned batch until no translation remains. This applies to native menus too. If asked to restart, use `menu-prepare` for the same branch; never submit old IDs. Show the validated final result, not unvalidated guesses.

## Extract exactly what the source says

- Follow the menu's reading order and actual sections. Preserve each original dish name and source page; add the name in the user's language separately. Keep meaningful descriptions, notes, serving time and channel with their rows. Set `source_locale` from established source text or labeling; use null when uncertain or mixed.
- Record each amount as displayed, with currency only when established by the source. Keep sizes, sets, add-ons, choices, regular/discount prices, market prices, tax and per-person qualifiers distinct. Never turn a range, unknown or omitted price into a single amount.
- Read legends and symbols as printed before assigning a note to a dish. Include explicit spicy, vegetarian, ingredients, allergen or preparation notes only when they are attached to the dish by the menu. Do not convert silence or a symbol you cannot identify into a safety claim.
- Distinguish a source's sold-out or unavailable marker from unknown availability. Preserve the source's original wording when a label or mark is uncertain.
- Read neighboring columns and rows separately. Do not pair an ambiguous price, symbol or note with a name. Keep unreadable fields unknown, retain partial rows when useful and mark the source incomplete when pages or entries cannot be read.
- Do not merge conflicting prices or variants across dine-in, delivery, pickup, different menu books or providers. Remove exact repeated evidence only when it refers to the same source row.

## Show the result

Show the saved menu grouped by source and section, with original text, returned translations (including options and notes), and exact displayed prices. Use the source links and label missing pages, unreadable fields, image-only or link-only material. Prepared-page completion does not prove the restaurant has no other menus. If asset reading is unavailable, give native items and the source link without inventing missing entries. Dietary notes are not a guarantee; confirm significant restrictions with the restaurant.
