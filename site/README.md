# tabetai site

Static demo site for tabetai, served from this folder.

Restaurant cards reuse the presentation templates and card CSS from
`src/tabetai/presentation/` in this repository instead of duplicating
them, so card design changes stay in one place.

All restaurants, addresses, phone numbers, and photos shown here are
fictional demo data.

## Shared assets

- `assets/tokens.css` holds the shared Obsidian × Champagne Gold tokens,
  `:focus-visible`, `prefers-reduced-motion`, and light/dark logo swap rules
  used by both `/` and `/about/*`.
- `assets/theme.js` loads synchronously in `<head>` to persist manual light/dark
  choice and prevent theme flash across page navigation.
- `assets/ui-mobile.css` and `assets/ui-mobile.js` handle mobile floating
  chrome, dynamic scroll insets, copy toast, and virtual keyboard compact mode.

## Page weight and accessibility

- `assets/cards.js` holds the demo card HTML, receipt template, and card
  translations. `loadCards()` fetches it after the page is up; do not inline it.
- Images are files under `assets/demo/`, `assets/mascot/`, and `assets/brand/`,
  listed in `window.__TABETAI_IMGS__`. Do not embed them as base64.
- `body.intro-playing` turns off blur and motion hidden behind the intro.

## Copy and translations

Public copy is generated from single sources; see
`docs/development/content-i18n.md`. In short:

- Homepage strings live in `i18n/site/home-<lang>.json` and are generated
  into `assets/i18n.js` by `python3 tools/build_content.py`. `index.html`
  loads that file; do not paste translations back into it.
- `about/**/index.html` are generated from
  `content/site/about-template.html` plus `i18n/site/about-<lang>.json`.
- `privacy/**/index.html` uses the same `content/site/document-template.html`
  chrome and the existing `privacy` block in each `i18n/site/home-<lang>.json`.
  The generic `/privacy/` entry detects the browser language using the same
  `assets/locale.js` as the homepage. Without JavaScript it displays the complete
  Traditional Chinese policy. All six localized URLs (including
  `/privacy/zh-tw/`) are stable, with the correct canonical and alternate
  metadata; they never redirect based on browser language. Footer links and
  old homepage `/#privacy` bookmarks go directly to the current page's locale.
  Privacy pages have no language picker or added analytics.
- `llms.txt` is generated from `i18n/site/llms.json` plus
  `content/facts.json` (countries, platforms, install commands, slogans).
- Demo card translations live in `i18n/site/cards-<lang>.json` and are
  generated into the `CARD_TR` line of `assets/cards.js`. The card HTML in
  that file is edited by hand.

Edit the sources, run `python3 tools/build_content.py`, and commit sources
and generated files together. `tests/test_build_content.py` fails when a
generated file was hand-edited or a translation lost a key.

## Quality scorecard (staged, not public)

The quality page uses this site’s shared document chrome and design tokens.
Its six-language rendering and aggregate validation live in
`tools/quality_scorecard.py`; the [data and review contract](../content/quality/README.md)
explains the local preview, source denominators, and publication gates.
No approved real-capture aggregate is checked in. Do not link, index, deploy,
or advertise synthetic preview results. The tool never modifies this folder.

## Syncing the page

This folder is the source of truth. A design made elsewhere, such as in Muse, is
an input: apply its changes to the current files here, never replace
`index.html` with an exported page.

1. Pull the latest `main` and start from its `site/` files.
2. Port only the parts that changed. Put new images under `assets/` and card data
   in `assets/cards.js`.
3. Run `python3 tools/check_site.py` before pushing.

The deploy runs the same check. If the Google tag, Bing verification, page weight,
or accessibility support is lost, it stops and the previous site stays live.

## Search and AI discovery

- `about/`, `about/zh-cn/`, `about/en/`, `about/ja/`, and `about/ko/` hold the
  static product description and single-source FAQ (`#faq`), readable without
  JavaScript. They are generated (see above), so they stay in step with
  `README.md` and `llms.txt` by construction.
- `robots.txt`, `sitemap.xml`, and `llms.txt` point crawlers to the public pages.
  Update `sitemap.xml` when adding a page or changing its content.
- `changelog/` is written during the deploy by `tools/changelog_pages.py`, from
  `CHANGELOG.md` and the published GitHub Releases, and is not committed. It reuses
  the header and footer of the about pages. To preview it, run the tool with the
  tags to show. It is listed in `sitemap.xml` in all six languages
  (Wayne's decision, 2026-12-30) so crawlers find it without the footer.
- The social preview is served as `social-preview-v3-1280x640.png`, rendered
  during the deploy from `social-preview-1280x640.svg`. Keep everything that
  matters inside the central 640x640 square: phones crop the wide image to
  that square in share sheets. The wordmark must stay outlined paths, never
  live `<text>`: the deploy runner has no CJK font and renders text as tofu
  boxes. Rename the PNG when the art changes so phones fetch the new one
  instead of a cached copy, and render it locally to check both the wide
  image and its center-square crop before pushing.
- `404.html` is the branded page for unknown paths. It is not in the sitemap.

<!-- liquid glass phone window sync: 887693e -->
