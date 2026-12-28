# V2 market and channel review

Historical JP and US review. Use the [V2.1 evidence register](v21-market-evidence.md) for the ten-market pilot.

Review snapshot from 2026-12-27. Recheck current permissions per field, attribution, derivative, retention, market and channel before use. No listed platform passed a blanket cross-user pooling review. Prefer licensed directories and restaurant contributions. If reuse is unavailable, keep orchestration common and data source-specific.

## Japan

One earlier CLI search per provider on a development machine, ten results each. Times include startup, some requests overlapped and caches were uncontrolled. Counts show rating / reviews / dinner budget / coordinates. The final column describes a separate second slot probe for two at 19:00 on 2027-01-14 across different restaurants. No transaction was attempted.

| Source | Seconds | Counts | Role and slot evidence |
|---|---:|---|---|
| [Tabelog](https://tabelog.com/help/rules/) | 0.996 | 10/10/10/0 | JP discovery baseline. Verify addresses in detail. Only nearby times, exact unknown. Audit existing seeds. |
| [TableCheck](https://www.tablecheck.com/en/policy/terms/) | 1.082 | 0/0/10/10 | Location, pricing and booking links. Further automated tests stopped pending permission. |
| [Ikyu](https://restaurant.ikyu.com/116101/) | 1.062 | 0/0/0/0 | Plan discovery. One available response, payment and final terms unverified. |
| [Hot Pepper](https://webservice.recruit.co.jp/doc/hotpepper/reference.html) | 1.397 | 0/0/8/10 | Area and category. No listed slot, unknown. Separate [request and instant booking](https://www.hotpepper.jp/yoyaku/notice/). Review [API conditions](https://webservice.recruit.co.jp/regulation.html) independently of web access. |
| [OMAKASE](https://omakase.in/terms) | 0.674 | 0/0/0/0 | Premium leads with coarse geography. No listed slot, unknown. Hand off on site. Keep alerts separate from waitlists. |

## OpenTable across markets

Explicit search and recommendation already had code paths. Muse location.get handles device positioning. The development connector also had post-selection match and offer logic absent from the reviewed public integration. Check each revision and host independently. Automatic mixed discovery was disabled. Keep [Ginza](https://www.opentable.jp/cuisine/best-sushi-restaurants-tokyo-metropolitan-area-ginza) opt-in pending local quality evidence.

Intercepted NYC and LA requests reused Tokyo coordinates. A New York sushi request omitted cuisine in autocomplete. A synthetic JP result survived US ranking. Some US profile and slug paths produced .jp links or failed ID extraction. Add negative fixtures before enabling either city. Sixteen mocked tests on development provide no live US coverage estimate.

## United States

- Evaluate OpenTable first for time-specific discovery in [NYC](https://www.opentable.com/new-york-restaurants/sushi) and [LA](https://www.opentable.com/cuisine/best-sushi-restaurants-los-angeles-arts-district). Assess [directory, availability and booking](https://docs.opentable.com/) independently. Check [partner terms](https://www.opentable.com/restaurant-solutions/api-partners/terms-and-conditions/) and host grants separately.
- Compare [Yelp search](https://docs.developer.yelp.com/reference/v3_business_search) and Google Places for broad discovery and disambiguation. Check [Yelp retention](https://docs.developer.yelp.com/docs/places-faq) and [Places policies](https://developers.google.com/maps/documentation/places/web-service/policies). Treat [Yelp reservations](https://docs.developer.yelp.com/docs/reservation) and [Actions Center](https://developers.google.com/actions-center/verticals/reservations/e2e/overview) as separate integrations.
- Use verified handoff links for [Resy](https://resy.com/security-center), [Tock](https://www.exploretock.com/sushi-yoshitake-new-york/search) and restaurant sites. Preserve release and payment rules. No automated polling or booking without independent approval.

US evidence covers public pages, documentation and local behavior. Live partner APIs, host connector, city quality, latency and transaction success remain unverified.
