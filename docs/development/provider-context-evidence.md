# Source-native branch and menu mention evidence

The context advisor may suggest a food for a validated destination without
claiming a venue offers it. An actual candidate's source-matched advisory is
more restrictive: the directory must establish the branch's actual locality
and the menu title must be from a verified native item source. Existing
availability, meal period, restrictions, booking and ranking rules are not
changed by this bridge. A printed title mention is **not** an ingredient,
allergen-absence, alcohol-content, local sourcing, current stock, seat, price,
preparation, health, or ranking guarantee.

## Locality inputs and honest coverage limits

`domain.context_evidence.native_locality` is an internal adapter factory, not a
public user input format. It preserves bounded native structured city, region
and country fields and the exact provider branch ID and originating field path
in `_branch_locality`. The request country, query area, area/genre display,
autocomplete subtitle, raw address substring, restaurant name, distance,
coordinates alone and UI-language text are never locality evidence.
`branch_locality(row, info, resolver, market)` validates the source identity and
country, reuses the existing exact city resolver and US-state qualification,
checks structured field contradictions, and returns one canonical actual city
scope or a bounded abstention reason. A matched city can establish its market
for a market-wide advisory in the consuming context component. No city or
country is inferred from the requested query. Generic or unknown fields cannot
prove a city. A localized TableCheck alternate spelling that does not resolve
cannot prove a scope on its own; if native address and recognized alternate
city/country conflict, both are rejected.

| Provider | Existing native source field | Acceptance / limitation |
| --- | --- | --- |
| iFoodie | Restaurant list/detail object's `city` | Dedicated Taiwan source with an actual native city label (e.g. 臺北市 or 台南市); no inferred locality from query or free-form street address. Operator ownership of its recommended dish list is not established, so those titles are not menu evidence. |
| OpenTable | `restaurant.address.city`, `.state`, optional `.countryCode`/`.country` in MultiSearch or identity-matched SSR `restaurantProfile.restaurant` | Match the exact source restaurant ID; independently recognized city/region, or native country plus exact city. Requested country and neighborhood display are not proof. |
| Tabelog | Source Restaurant JSON-LD postal locality, region, country | Flexible directory reads require the full HTTPS restaurant route on the node to agree with the requested branch. The native compound form `東京都中央区銀座` yields a supported ward only when the independent prefecture field and branch route agree. A prefecture on its own is never a city; adjacent municipalities and unsupported forms abstain. |
| TableCheck | Native `shop.address` or `shop.alt_address` city, region, country | Exact native shop slug, use known native ward/prefecture and reject conflicting or unsupported values. Unknown romanization cannot establish a city. |
| Yelp | Exact encoded business object's `location.address.city`, `regionCode`, optional country | Structured exact city/state can establish scope; raw one-line address or suggest-result subtitle cannot. |
| Google Maps | Current verified `google_places._place` shape has a formatted address and coordinates, no validated standalone city components | No actual locality claim from these fields. Abstain until a verified structured field exists. |
| Naver | Source-language `business.base.roadAddress` / `business.base.address` on the independently returned numeric place ID | The optional directory reads the Korean profile once. Recognized metropolitan administrative prefix, district, road (or legal neighborhood) and building/lot number are required. If both fields are present, they must agree on city and district; unknown formats, ordinary normalized address text, listing query and nearby locations are not evidence. No second detail read or geocoding. |
| Other adapters | No new validated structured locality mapping in this change | Abstain rather than assuming the query's geographic scope. |

All additions are projections of source responses already read by the current
adapter. No extra field-discovery requests, network calls, geocoding, scraping,
new provider access or rights assumptions are introduced. The internal
observations are not raw response objects, and private/session fields are not
retained. For production coverage, unknown rows count in the denominator; a
sanitized adapter test is not a measured live-provider hit rate.

## Menu title identity bridge

The existing source-owned OpenTable `restaurantProfile.menus.menuData` and Naver
`business.placeMenus.items` parsers attach a native item title digest to the
exact provider branch identity before any translation. Native Tabelog menu
items already carry `source_url`; the source menu URL must be the same
restaurant's `/dtlmenu/` path, not another branch, reviewer, generic page or
source host. Existing accepted first-party `official_items` must retain the
actual item source URL matching the verified first-party menu link. A linked
operator source without matching item/branch evidence does not qualify. The
helper rejects user recommendations, reviews, menu hints, sections, delivery or
pickup channels, options, documents, course-only catalogs, sold-out/unserved
items, mismatched provider IDs, and edited original native names.

`menu_matches(title, approved_exact_alias_map)` operates only on the accepted
native item name (never review text, menu descriptions, translations alone, or
query strings). The caller's alias map contains the existing globally unique,
exact canonical identities; no word stemming, unreviewed translation, semantic
ingredient expansion or market-specific food matching rule is added. Unicode
word boundaries apply to spaced text and only an exact at-least-two-character
known CJK alias at the start of a native title token is eligible in concatenated
scripts. Longest non-overlapping recognized aliases are retained. General
absence/imitation/substitution/flavor markers abstain, and a native negated
variant cannot turn a positive base title into an advisory. Unknown or interior
ambiguous substrings are not guessed. Examples using the current catalog:

- `Pumpkin Pie Slice` mentions pumpkin pie; `not pumpkin pie` abstains.
- `芒果冰` mentions mango and `草莓蛋糕` mentions strawberry, not actual ingredient
  or local sourcing. `非草莓蛋糕`, `草莓風味`, and unmatched interior `新鮮草莓蛋糕`
  abstain rather than silently infer a lexical boundary.
- `사과 주스` mentions the existing Korean apple label; English singular `apple`
  is not synthesized from the stored plural `Apples`. `pineapples` is not a
  whole-word match to `Apples`.
- A recognized name printed as a larger title says only that the source printed
  those words. This is a provisional advisory route, never additional reviewed
  numerical score evidence.

`tests/test_provider_context_evidence.py` exercises actual sanitized native
provider parser paths, wrong source IDs, wrong states/countries, conflicting
actual cities, unsupported/unknown source fields, title-boundary and provenance
counterexamples. It uses already available provider response shapes and test
fixtures. No real restaurant request, booking or paid query is made.
