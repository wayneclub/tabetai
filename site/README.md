# tabetai site

Static demo site for tabetai, served from this folder.

Restaurant cards reuse the presentation templates and card CSS from
`src/tabetai/presentation/` in this repository instead of duplicating
them, so card design changes stay in one place.

All restaurants, addresses, phone numbers, and photos shown here are
fictional demo data.

## Search and AI discovery

- `about/` and `about/en/` hold the static product description and FAQ, readable
  without JavaScript. Keep them in step with the root README files.
- `robots.txt`, `sitemap.xml`, and `llms.txt` point crawlers to the public pages.
  Update `sitemap.xml` when adding a page or changing its content.
- The social preview is served as PNG, rendered from the SVG beside it.

<!-- liquid glass phone window sync: 887693e -->
