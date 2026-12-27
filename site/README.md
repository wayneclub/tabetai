# tabetai site

Static demo site for tabetai, served from this folder.

Restaurant cards reuse the presentation templates and card CSS from
`src/tabetai/presentation/` in this repository instead of duplicating
them, so card design changes stay in one place.

All restaurants, addresses, phone numbers, and photos shown here are
fictional demo data.

## Page weight and accessibility

- `assets/cards.js` holds the demo card HTML, receipt template, and card
  translations. `loadCards()` fetches it after the page is up; do not inline it.
- Images are files under `assets/demo/`, `assets/mascot/`, and `assets/brand/`,
  listed in `window.__TABETAI_IMGS__`. Do not embed them as base64.
- `body.intro-playing` turns off blur and motion hidden behind the intro.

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

- `about/` and `about/en/` hold the static product description and FAQ, readable
  without JavaScript. Keep them in step with the root README files.
- `robots.txt`, `sitemap.xml`, and `llms.txt` point crawlers to the public pages.
  Update `sitemap.xml` when adding a page or changing its content.
- The social preview is served as PNG, rendered from the SVG beside it.

<!-- liquid glass phone window sync: 887693e -->
