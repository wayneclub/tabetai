# Shared context guidance

The guide and ordinary recommendation use one request-scoped, release-pinned
context advice service, `application/food/context_guidance.py`. It queries
the existing trusted reviewed and admitted provisional SQL projections once
each, builds the existing pure `MealContext` evidence records, and retains
the same exact locality, source freshness, date, scoped conditions and
identity rules. It introduces no new provider, model, database, food
taxonomy, holiday or hemisphere assumption.

The normal guide keeps its established `directions`, recipes, provenance
and preference handling. In addition, `context_directions` contains separate
qualitative contextual search leads where applicable. A lead is not a
restaurant, menu, verified full meal, availability, price, nutritional or
dietary-safety assertion. A provisional direction retains original draft
status, confidence, source links and locators, caveats, scope and release
digest; it never changes a numeric rank. A crop's local peak production
listing or ceremonial ingredient is not a prepared dish. Search labels come
from the exact stored identity and the existing market language config, with
a unique exact reverse identity match; labels-only records confer no recipe
or meal-role knowledge. Labels without an exact search term still provide
advisory context, but must not become guessed provider queries.

The guide's `context_guidance` status distinguishes a scoped direction from
neutral fallback and includes provenance counts, known release digest and
non-sensitive unknown codes. It is not a successful restaurant search. The
food or occasion may be absent from the local corpus; missing date, wrong
region, unknown occasion, expired admission or unavailable/untrusted catalog
must stay neutral rather than fabricate culture facts.

Use the actual destination and local date supplied by the user; omit a date
when not known. `food guide --market JP --area Tokyo --date YYYY-MM-DD
--occasion-id occasion:new_year --language en` uses an explicitly requested
New Year theme, not a calendar assertion. `--occasion-id` accepts repeated
exact typed identifiers, with no guessing of occasion from a month or bare
holiday flag. Date-only access to named holidays remains neutral until a
trusted named, dated local calendar occurrence is available; crop scope uses
explicit authored months. A known locality is resolved by the existing
destination validator. The legacy Japanese reference-only route, when used
without an explicit occasion, retains its original shape.

An explicit food topic can receive advice only for its exactly resolved
canonical subject. The ordinary user query is unchanged, and reviewed
signals for explicitly requested food are advisory only, not numeric rank.
Unrelated or ambiguous topics, restrictions or preferences are not replaced
by provisional context. A host can present the source-backed leads as
choices and use the existing search pipeline for the user's explicitly
selected direction. Do not add a hidden alternative query or convert
ingredient/ceremonial evidence into food composition or dietary claims.
The `search_role` is `explicit_choice_only` absent a separately established
meal role. Selection and the usual venue/menu/availability confirmation
remain outside the guidance service.

`food guide --context-mode off` restores ordinary guide output. The ordinary
recommendation's off/shadow modes and scoring gates remain separate. The
service supplies `ContextGuidance.inference` to the existing reviewed score
and keeps `ContextGuidance.advisory_signals` for qualitative matching,
including exact explicit food. It does not require or enable untrusted
preview evidence.

Acceptance uses actual bundled catalog rows with fictional request contexts,
and no external provider or actual booking; a live recommendation should
separately report verified venue evidence instead of treating a guide result
as proof of success.
