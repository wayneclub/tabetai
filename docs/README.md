# Tabetai documentation

- [Runtime boundaries and extension checklist](decisions/0002-runtime-boundaries.md) covers imports, directory feeds and installation compatibility.

- [V2.1 discovery across all eligible platforms](architecture/v21-discovery.md) covers diversity, coverage accounting and selective refresh.

- [Start V2.1 here](development/v2-handoff.md) · [Implementation sequence](development/v2-plan.md) · [Cross-market routing and pool cache](architecture/v21-routing.md)
- [Ten-market evidence and pilot channels](integrations/v21-market-evidence.md) · [Reproducible V2.1 checks](operations/v21-validation.md)

- V2 review covers [design](architecture/v2-design.md), [API](architecture/v2-api.md), [markets](integrations/v2-markets.md) and [validation](operations/v2-validation.md).
- [Runtime skill](../integrations/muse/SKILL.md): what Muse reads first. It holds the recommendation and opens the other files.
- [Flow after a pick](../integrations/muse/FLOW.md): order and gates from a pick to the visit.
- [Architecture](architecture/README.md): source layout, ownership, and extension points.
- [Japanese food understanding](architecture/food-understanding.md): lexical discovery, optional reasoning workflows and remaining rollout targets.
- [Food knowledge authoring](development/food-knowledge-authoring.md) covers draft import, validation and release checks.
- [Food-understanding requirements](architecture/food-understanding-requirements.md): host requirements for the Tabi knowledge engine.
- [Booking records](architecture/booking-records.md): identity, selection and safe writes for the local booking list.
- [Destination markets and public indexes](architecture/market-routing.md) covers source selection, rollout and local lookup.
- [Multi-provider search plan](architecture/multi-provider-search.md): implemented commands and original design.
- [Data integration plan](architecture/data-integration.md): runtime facts, seller offers and rollout checks.
- [Ranking formula](architecture/ranking.md): weights, preference bonuses and penalties.
- [Development](development/README.md): naming, tests, and documentation rules.
- [Writing skill instructions](development/skill-authoring.md): which file owns each rule, and how to add one.
- [Project and skill discovery](development/discoverability.md): repository topics and agent entry points.
- [Muse acceptance](integrations/muse-acceptance.md): install and iPhone verification.
- [TableCheck integration](integrations/tablecheck.md): current adapter and original handoff plan.
- [OpenTable integration](integrations/opentable.md): host-mediated booking channel through Muse's built-in connector; verified check and implementation seam.
- [Yelp integration](integrations/yelp.md): signed-out GraphQL search, ratings, reviews, menus and photos.
- [Tripadvisor integration](integrations/tripadvisor.md): signed-out GraphQL search, ratings, reviews, locales, menus and photos.
- [iFoodie integration](integrations/ifoodie.md): signed-out JSON search, ratings, reviews, filters and photos.
- [inline integration](integrations/inline.md): signed-out dining search, booking JSON, menu photos and seats.
- [Naver Place integration](integrations/naver.md): signed-out GraphQL search, ratings, reviews, locales and photos.
- [Kakao Map integration](integrations/kakao.md): signed-out Daum search and place API, ratings, reviews, menus and photos.
- [Catchtable integration](integrations/catchtable.md): signed-out keyword search, ratings, reviews, menus, photos and seats.
- [Wongnai integration](integrations/wongnai.md): signed-out HTML search, ratings, reviews, menus and photos.
- [OpenRice integration](integrations/openrice.md): signed-out JSON search, ratings, reviews, menus and photos.
- [Official-site booking](integrations/official-site-booking.md): seats on the restaurant's own booking page when the platforms are full.
- [Google Maps favorites](integrations/google-maps-favorites.md): batch save into a named list from the signed-in tab, and what is verified.
- [Card design](../integrations/muse/DESIGN.md): principles, tokens, card layouts and layout checks.
- [Muse widget limits](operations/muse-widget-limits.md): what was tried on a device and what failed.
- [Performance](operations/performance.md): request budgets, benchmarks, and rollout limits.
- [Mixed search optimization plan](operations/mixed-search-plan.md) (proposal) covers latency, candidate loss and the five-city comparison.
- [Decision record: Provider-neutral source layout](decisions/0001-provider-neutral-source-layout.md).
- [Privacy and third parties](operations/privacy-and-third-parties.md): booking-record privacy rule and external services.
- [Plain-HTTP booking](operations/plain-http-booking.md): what can be plain HTTP (vacancy API, form pre-check) and what stays in the browser (auth, card/3D, submit).
