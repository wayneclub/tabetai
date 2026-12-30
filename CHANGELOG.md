# Changelog

All notable changes to Tabetai are recorded here. Versions follow
[Semantic Versioning](https://semver.org/): MAJOR for breaking changes,
MINOR for new features, PATCH for fixes. A version is only cut when Wayne
says to release — see `docs/development/releasing.md`. The installed
skill's `VERSION` file carries the version it was installed from, and the
update check compares it against the latest GitHub Release.

## [Unreleased]

## [1.0.0] - 2026-12-29

First public release.

### Added

- Restaurant finding, comparison cards, and booking in Japan, Korea,
  Taiwan, and the US, each using that country's platforms (Tabelog,
  TableCheck, Ikyu, Hot Pepper, OMAKASE; Naver, Kakao Map, Catchtable;
  inline, iFoodie, Google Maps; OpenTable, Resy, Yelp, Google Maps).
- Cross-platform comparison of the same shop: open slots, prices, points,
  and cancellation rules side by side.
- Bookable-only recommendations and waitlist watching: when a wanted
  shop is full, Tabi watches for a seat and notifies — or books at once
  when the user pre-authorized it.
- Honest ranking with remembered preferences and dietary restrictions;
  season, time-of-day, and temperature context; places still open now
  are verified against opening hours.
- Favorites with nearby reminders and export, trip meal itinerary
  planning, booking change/cancel, and day-before reminders.
- First-run guide after install, five-language UI (zh-TW, zh-CN, en, ja,
  ko), and update detection: users are told when a new release is out and
  can update with one tap, with an opt-in proactive notice hook.
- Consent-first bug reports that open a classified GitHub issue.
