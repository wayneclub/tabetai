# Shared directory storage review (2026-12-28)

Operational decision for this installation. No marketplace contract or
licensed content feed was supplied. A successful network read is not evidence
of rights. Read the applicable product and territory terms before changing a
grant. This review does not authorize automated access to marketplace pages.

| Channel | Shared decision and evidence |
| --- | --- |
| [Google Places](https://developers.google.com/maps/documentation/places/web-service/policies) | The official API exempts Place IDs from caching restrictions. No automatic transfer to the present Maps web reader. Do not retain Google results, ratings, photos or reviews. |
| [Tripadvisor](https://tripadvisor-content-api.readme.io/reference/api-master-terms-new) | The licensed API refers to a separate caching policy. No commercial API grant here. Do not ingest site or API responses. |
| [Yelp](https://terms.yelp.com/tos/en_us/) and [OpenTable](https://www.opentable.com/c/legal/terms-and-conditions/) | Automated access and indexing restrictions. No import of their records or use as feed crawlers. Review authorization separately for existing live adapters. |
| [Resy](https://resy.com/terms) and [inline](https://inline.app/tos) | No verified rights to redistribute directories, booking records or inventory. |
| [iFoodie](https://ifoodie.tw/privacy) | A privacy policy does not license restaurant lists. No shared ingestion. |
| [Tabelog](https://tabelog.com/help/rules), [Ikyu](https://www.ikyu.com/terms/service/), [TableCheck](https://www.tablecheck.com/en/join/terms/) | No shared listing, review, image or plan ingestion. Check the relevant service terms and written exceptions before use. |
| [Hot Pepper](https://webservice.recruit.co.jp/) and [OMAKASE](https://omakase.in/legal) | No confirmed applicable license for cross-user discovery storage. No ingestion. |
| [Naver](https://policy.naver.com/rules/service.html), [Kakao](https://developers.kakao.com/docs/en/kakaomap/common), [Catchtable](https://www.catchtable.net/legal/terms) | No confirmed redistribution grant. No ingestion. This includes work in progress outside this release. |

The editorial feed checks only reviewed first-party restaurant sites.
Its fields are restaurant name, manually assigned broad cuisine, city scope,
restaurant website, public outbound URL without query strings or fragments,
link destination type, internal key and operational timestamps. No platform
search responses, rankings, reviews, photos, menus, price, availability,
personal preferences, profiles, party plans, cookies or visit history.
The destination tag identifies where a link points. It does not claim approval
by that platform. Do not collect arbitrary user URLs. Review any removal request
at the source and disable the entry in D1 before editing the manifest.

## Separate LEARN title scope

This directory review does not grant retention or cross-user display of
restaurant menu titles, including first-party pages or platform menu panels.
The LEARN Worker accepts aggregate counters only, discards branch/title
payloads, withholds its historical public title feed and stops automatic
branch-title rechecks. The ordinary per-request source-linked menu workflow
and official outbound-link directory remain independent. Historic D1 title
rows are not deleted by this change; review their exact source grants and
authorize any retention remediation separately.
