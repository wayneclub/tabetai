# View a restaurant's menu

Use only for one identified branch's requested menu. No image/PDF reads during recommendations; no booking authorization.

## Read the selected menu

- Reuse the card's summary and 1-based index. Look up a named restaurant's exact branch; ask only if ambiguous.
- For a selected card run:

```bash
python3 ~/workspace/custom-skills/tabelog-booking/bin/tabelog.py menu-prepare --summary <summary> --index N --lang <lang>
```

- Use returned native or cached menus. Read only requested assets for this branch. Keep the run and request; follow its schema and source IDs.
- Read assets with Muse in printed order, at most six per batch. Do not re-download, rasterize, re-read or expand them yourself.
- Continue the same run with `menu-prepare --run <run> --continue <token>`. Give at most one progress update on a long menu.
- Submit newly read originals via `menu-save --run <run> --brief` with its JSON schema on stdin. Leave translations null. Cached pages merge automatically; honor validation errors.
- If `translation_required`, use only `translation_pending` fields, language and context. Preserve qualifiers. Submit `{id: value}` via `menu-save --run <run> --translations --brief`: use a translated string, `{"text": original, "status": "preserved"}` only when deliberately retaining target-readable text or a proper name, and null if unable to translate. Do not mark untranslated text as translated.
- Repeat translation batches, including native menus. To restart, run `menu-prepare` for the same branch; never reuse old IDs. Show only validated results.

## Extract exactly what the source says

- Follow printed order and sections. Preserve original names and source pages; add translations separately. Keep descriptions, notes, serving time and channel with each row. Set `source_locale` from established source text or labeling; use null when uncertain or mixed.
- Keep printed amounts and only source-shown currency. Keep sizes, sets, add-ons, choices, regular/discount, starting and market prices, tax and per-person qualifiers distinct. Use starting_price or up_to_price for a printed bound, retain its original qualifier in price_display and leave amount_display null. Never turn ranges, bounds, unknown or omitted prices into single amounts.
- Read legends and symbols as printed before assigning a note to a dish. Include explicit spicy, vegetarian, ingredients, allergen or preparation notes only when they are attached to the dish by the menu. Do not convert silence or a symbol you cannot identify into a safety claim.
- Label `description_source` values `ai_mate_desc` and `recommend_reasons` as provider-generated; never treat them as restaurant-stated dietary claims.
- Distinguish a source's sold-out or unavailable marker from unknown availability. Preserve the source's original wording when a label or mark is uncertain.
- Read columns and rows separately. Do not pair ambiguous prices, symbols or notes; keep unreadable fields unknown. For unprepared_pages, submit partial status with unresolved reasons; items in visible parts need the actual delivered tile ID and order (row-major). Do not mark unavailable pages inspected. Native PDF text is only a review hint, never a confirmed item.
- Do not merge conflicting prices or variants across dine-in, delivery, pickup, different menu books or providers. Remove exact repeated evidence only when it refers to the same source row.

## Show the result

Show saved native and visual items separately by source and section, with originals, returned translations (including options and notes), and exact displayed prices. Label `menu_freshness: unconfirmed` prices as prior, not current. Label untranslated fields when `localization_complete` is false, separately from missing sources or pages. Link sources. Prepared pages are not full inventory. If visuals are unavailable, show verified native rows and links, not guesses. Confirm significant dietary restrictions with the restaurant.
