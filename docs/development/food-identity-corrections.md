# Food identity corrections

## 2027-01-01 — Korean clam soup vs Japanese miso soup

Corrected one legacy label from `editorial/food-authoring/legacy/drafts/platform-menus.json`:
`dish_variant:shijimi_jiru` had the Korean display label `재첩국`, even
though the existing Japanese, English and Chinese labels describe a Japanese
clam soup, specifically miso soup in the English and Chinese labels.

The Korean Food Promotion Institute [800 menu-term workbook](https://www.data.go.kr/data/15129784/fileData.do)
(item 195, sheet 1, row 198, native name F and descriptive cells G/I)
describes a Korean freshwater marsh-clam broth with scallions or chives
and an association with Hadong. The Japanese Ministry of Agriculture's
[Shimane shijimi-jiru example](https://www.maff.go.jp/j/keikaku/syokubunka/k_ryouri/search_menu/menu/shijimijiru_shimane.html)
specifically includes miso. These are different preparations; neither
source establishes a universal recipe for every clam soup.

The acquired KFPI workbook hash is
`ea232cbba70390ba60844deda334912727eb0628df76ef7ceced6ecda5276938`
(490,220 bytes), the same as the archived 800-row reference metadata.
Only short factual identifiers and original source-scoped summaries are
used. No workbook, recipe prose, third-party material, health claim or
restaurant fact is republished. MAFF material is a reference for the
identity distinction; no photos or instructions are copied.

Remove only the incorrect Korean label from the old Japanese dish. Preserve
the Japanese identity and every other old label/alias (including the separate
ingredient `ingredient:shijimi` with Korean label `재첩`). Use a distinct
Korean draft lexical ID `dish_variant:jaecheop_guk` for the native dish,
subject to the ordinary exact-label projection checks. Missing translations
remain unset; the historic KFPI match report is a snapshot of the prior
lookup, not approval of the incorrect mapping. The approved core crosswalk
does not contain either dish and is unchanged.
