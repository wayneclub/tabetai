# Inspect a bounded food-name neighborhood

This developer preview is for inspecting **identity vocabulary**, not
ingredients, allergy advice, restaurant evidence, availability, community
quality, global coverage or recommendation wins. The same-name crosswalk is
not an evidence-bearing two-hop food path. No external provider, live query,
personal information, holdout, editorial notes or draft relationship is an
input. No generation or comparison endpoint accepts an arbitrary graph file.

```sh
python tools/graph_preview.py --output /tmp/tabetai-graph-preview
python tools/graph_publication_review.py               # fingerprint; never publishes
python -m unittest discover -s tests -p 'test_graph*.py'
python tools/check_graph_preview_browser.py            # optional local Playwright + Chromium
```

Use `TABETAI_TEST_CHROMIUM` for an existing development Chromium executable.
Six generated HTML pages reuse the existing document renderer, typography and
theme tokens. The generator writes only to an empty staging directory outside
`site/`; it changes no navigation, sitemap, production SEO, build task or
release workflow. For local browsing, serve the existing `site/` chrome/assets
at the same loopback origin and mount the preview's `graph/` subtree, as the
browser acceptance script does. No JS, stylesheet, image or data request leaves
that local origin. There is no remote graph service. The preview works without
JavaScript; with scripts, the native select and SVG nodes focus a single
neighborhood and the arrow direction remains explicit in the equivalent list.

**Scope and provenance.** A public seed allowlist selects only bounded
canonical old→current crosswalk neighbors from the validated bundled SQLite
release. Only approved lexical relation types are rendered. Edges read from
the older entry's perspective, as in the authoring guide. Identical canonical
nodes are not culinary edges. One initial hop, at most two for the staged
interactive neighborhood; caps are 12 nodes / 20 edges initially, 30 / 50 on
desktop, and 12 / 18 on mobile. No whole-catalog payload or unbounded export.
The scoped inventory shows retained and currently visible nodes/links,
the single data-source projection, zero displayed reviewed culinary links,
and an explicit notice if staging bounds caused omissions (no guessed global
denominator). These are not counts for the entire database.
The default sample is the former beef-noodle term and its two more specific
current entries. Small components are intentionally small. Each page identifies
release/version, data revision and SHA-256, source and build time. Build time
is **not** a review date. Spanish labels fall back explicitly if unavailable.
The graph is static under reduced-motion preferences.

**Publication stays off.** Pages have no canonical, sitemap entry or public
inbound link; they explicitly request noindex/nofollow. Do not use noindex
as an access control. The generator does not copy Private QA data at all.
Even an approved candidate never changes `site/`. To verify evidence for a
future separate human publication decision, run
`python tools/graph_publication_review.py --review-dir "$PRIVATE"` on a clean
committed checkout. The private directory must contain:

- The existing [quality publication contract](../../content/quality/README.md):
  `aggregate.json`, `approval.json`, digest-named source JSON files under
  `reports/`, `evidence.receipt` and `quality-review.receipt`. The quality
  validator verifies the exact release, sources, real captured observations,
  independent review and expiry, not a test-fixture pass.
- A distinct `graph-review.receipt` after actual review of the bounded graph
  and rights; `graph-review.json` binds schema 1, scope
  `graph_identity_candidate`, status `independent_source_rights_and_projection_review`,
  all six locales, `catalog_sha256`, `projection_sha256` (the six rendered
  pages and two asset fingerprints), `quality_aggregate_sha256`,
  `human_review_receipt_sha256` (the graph review) and `reviewed_at_utc`.
  An unrelated quality page receipt alone cannot unlock the graph. An attested
  receipt is not a cryptographically verified human identity.

No such reviewed graph-specific publication pack is provided. A finished
browser matrix is not a native-host run or an independent human review.
Paired evaluation is a separate developer workflow; see the graph evaluation guide in the documentation index.
