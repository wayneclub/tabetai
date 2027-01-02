# Content and translations: one source, generated pages

Public copy exists in six languages (English, Traditional Chinese,
Simplified Chinese, Japanese, Korean, Spanish). It is never edited in six places.
Each surface is generated from one structure plus translation data, and
`tests/test_build_content.py` fails when a generated file was hand-edited
or a translation lost a key.

## Where to edit

| Surface | Edit | Generated (do not hand-edit) |
|---|---|---|
| Shared facts: countries, platforms, install commands, slogans, install hint | `content/facts.json` | — |
| README structure | `content/readme/template.md` | `README.md`, `README.zh-TW.md`, `README.zh-CN.md`, `README.ja.md`, `README.ko.md`, `README.es.md` |
| README English text | `content/readme/en.json` | (same) |
| README translations | `i18n/readme/<lang>.json` | (same) |
| Document chrome (About and Privacy) | `content/site/document-template.html` | shared generated static pages |
| About pages | `content/site/about-template.html`, `i18n/site/about-<lang>.json` | `site/about/**/index.html` |
| Privacy policy (all locales) | `i18n/site/home-<lang>.json` → `privacy` | `site/privacy/**/index.html` |
| Homepage strings, including the demo's dates, stations and areas (`demo`) | `i18n/site/home-<lang>.json` | `site/assets/i18n.js` |
| Demo card translations | `i18n/site/cards-<lang>.json` | the `CARD_TR` line of `site/assets/cards.js` |
| llms.txt | `i18n/site/llms.json` (+ facts) | `site/llms.txt` |
| Quality scorecard (unpublished staging only) | `content/site/quality-template.html`, `content/site/quality.css`, `i18n/site/quality-<lang>.json`, reviewed aggregate | Isolated staging via `tools/quality_scorecard.py`; see [contract](../../content/quality/README.md) |
| Changelog page | `CHANGELOG.md`; its headings and labels in `i18n/site/changelog.json` | `site/changelog/**` at deploy time (`tools/changelog_pages.py`) |

After editing any source, regenerate and commit sources and generated
files together:

```sh
python3 tools/build_content.py
python3 tools/build_content.py --check   # what the test runs
```

## Rules

- Adding a README block: add the key to `content/readme/en.json`, every
  `i18n/readme/*.json`, and a `{{key}}` placeholder in the template. A
  missing translation fails the test instead of silently shrinking that
  language's README.
- Adding a country or platform: edit `content/facts.json` once. README,
  about pages and llms.txt all render from it; capability labels live in
  each locale file under `caps`.
- Install commands in `content/facts.json` are the approved sentence
  users paste into their Muse. They must stay byte-for-byte identical
  across README, about and the homepage install box; the generator is
  what guarantees that. Do not reword them casually.
- The homepage install box hint is one line ("copy this and paste it").
  Install-statistics disclosure lives in the privacy section, not in the
  install box. Its existing translated policy text and revision date
  are rendered as static privacy pages, not copied into the demo JavaScript.
  The privacy pages do not load the analytics tag. The generic
  `/privacy/` entry has the Traditional Chinese policy for no-JavaScript
  visitors and uses the homepage's shared browser-language detector otherwise.
  Fixed locale URLs, including `/privacy/zh-tw/`, never redirect. All website
  footer links select the current page's language; no privacy-page selector
  or new preference storage is used.
- Demo cards are fictional data written in zh-TW. `i18n/site/cards-<lang>.json`
  maps each zh-TW text to its translation, and every file lists the same
  texts. `null` means the language has no entry of its own: the page then
  uses the patterns in `locText()` or shows the zh-TW text. The card HTML
  and receipt template in `site/assets/cards.js` are still edited there.
- Language names in the homepage menu come from `language_names` in
  `content/facts.json`.
- `tools/changelog_pages.py` borrows the about pages' head, header and
  footer with regular expressions. Keep the about template's tag and
  attribute order; `tests/test_changelog_pages.py` guards the contract.

Quality-scorecard metrics are language-neutral; translate labels, never the
measurements. The staging tool does not generate or modify any production
route or sitemap without a distinct publication workflow. Its default local
preview is methodology-only and carries no public SEO identity.
