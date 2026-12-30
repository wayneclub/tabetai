# Changelog

All notable changes to Tabetai are recorded here. Versions follow
[Semantic Versioning](https://semver.org/): MAJOR for breaking changes,
MINOR for new features, PATCH for fixes. A version is only cut when Wayne
says to release — see `docs/development/releasing.md`. The installed
skill's `VERSION` file carries the version it was installed from, and the
update check compares it against the latest GitHub Release.

## [Unreleased]

<!-- Add one line for each change that a user notices, under Added, Changed or Fixed.
Before a release, add one line for each language:
Summary (zh-TW): / Summary (zh-CN): / Summary (en): / Summary (ja): / Summary (ko): -->

### Added

- RedNote (Xiaohongshu) notes about a shop can be read next to its platform reviews.
- Dishes on the rise in Taiwan, Korea and the US, learned every week from Google Trends and Naver, next to those in Japan.

### Changed

- Cards show only photos that the restaurant itself keeps on a platform. Photos from reviews, diners and blogs are gone, so some cards have fewer. A platform's cover photo is used only when there is no official one.
- Cards in the US and Taiwan follow the choice two to four seconds sooner: other platforms are asked while the host is choosing.
- US candidates arrive one to two seconds sooner: OpenTable photos load while the host is choosing.
- A Korean restaurant without a stated price shows the usual prices of its menu, marked as menu prices.
- The first cards follow the choice up to about two seconds sooner: Google's slow newest reviews are asked for first, while the host is still choosing.

### Fixed

- When Tabelog asks for a pause, points, visit history and booking checks heed it too, instead of asking again.
- Ranks 6 to 10 of a search without a cuisine are now the places that were chosen, not the first ones of a list.
- Cards that had no photo now have one: the restaurant's own upload first, then a cover. Photos from reviews stay out. A place without either shows Google's picture of its storefront.
- A photo that is too big or fails to load no longer leaves the card empty.
- Far more cards in Taiwan and Korea show the Google rating, because shops are looked up by their local names.
- Korean cards from Naver also show the shop's Korean name, for a map or a taxi.
- Naver's introductions and food labels are fully in Traditional Chinese for readers in Taiwan.
- A shop in Taiwan that Google first gave in English shows its Chinese name and address.
- Opening hours no longer disappear when the page adds a note about some weekday. The card says that there are more notes.
- A review that Google lists twice appears once on a card.
- A link to a restaurant's own site, Facebook or Instagram is no longer called its menu.
- Abroad, places close to the asked cuisine fill the last ranks, not any well rated restaurant.
- Over 50 more big cities are recognised by name, such as Vienna, Prague, Madrid, Istanbul, Mumbai and Queenstown.
- A US state after a city now decides the country: "Vienna, Virginia" is in the United States.
- Searches in Hong Kong and Thailand work again: they stopped before the first card.
- A search for a date, or for now, works in 132 more countries and regions, such as Macau, Malaysia, Vietnam and Austria.
- Macau, Kuala Lumpur, Ho Chi Minh City, Bali, Lisbon and Manhattan are recognised by their Chinese names.
- A sushi shop is no longer offered for a seafood search because it came from the list of a similar cuisine.
- Abroad, sushi bars filed under "Japanese" come before restaurants of another cuisine.
- When a platform asks for a visitor check, Tabetai leaves it alone for a while and goes on with the others.
- Taiwan searches no longer look up Google Maps places a second time, so more cards show their Google rating, and Google's reviews and prices are waited for at most 8 seconds.
- Korean barbecue searches recognise Naver's own labels, so cafes and pizza places no longer stand above barbecue restaurants.
- An izakaya that also sells the asked dish no longer takes a card from a restaurant of that cuisine.
- A dish that is past its craze is no longer called popular in any country, even when it is above last year.
- A search for a dish on the rise in Taiwan, Korea or the US puts places that serve it first and says when nothing confirms it.
- Asking what is popular in Japan, or for a group or late-night dish there, works in every language instead of finding nothing.
- Dishes on the rise show their name in the reader's language next to the local one.
- A search for steak no longer counts tartare, steak fries or a steak sandwich, and one for an iced latte no longer counts a "Spice Latte".
- Dishes such as ラムしゃぶ, 海老 and ユッケ now have a cuisine, so they can be trends and be searched by name alone.
- A search in a small country no longer recommends a shop on another continent.
- San Jose in Costa Rica, and Tbilisi and Batumi in Georgia, are recognised.
- Cards show "24 hours" and comma-separated opening days as a tidy table, and Hong Kong price bands say HK$.
- Hours that a page lists apart for lunch and dinner are shown by day, with its closing day and last orders.
- Closing dates that a shop writes in its notes, such as those of the new year, are shown on the card, marked with a moon in its calendar, and count as closed for a visit.
- Naver places with one line for every day, or with a holiday this week, show their weekly hours, and a day they close for the holiday is marked.
- inline places name their cuisine in words, not in codes such as "sichuanCuisine".
- A Korean guest in Korea gets the Korean names, addresses, hours and reviews of a place, not a Chinese translation.
- English and Korean reviews give strengths and weaknesses too, not only Chinese ones.
- Ramen shops outside Japan are no longer said to be cash only, and their cards no longer say that a Tabelog rating is missing.
- Comparisons show a photo whenever the card has one, and prices in Taiwan dollars as NT$, without a yen sign.
- A comparison names a place the cheapest or the nearest only when no other shares that price or distance.
- Notices in a course list, such as "cannot be booked", closing dates and shareholder vouchers, are no longer shown or recommended as courses.
- Phone hours and long booking notices beside the opening hours no longer hide the weekly table.
- A shop that Google lists as closed on the asked day gives its card to the next one.
- Tags that wrap line up with the row above, with the face at mid height.
- The word "review" in a review no longer gives a shop the View tag.
- Every strength and weakness of a shop has its icon again.
- A shop whose page says it closed for good is no longer suggested.
- Dishes that reviews praise are names of food. Pieces of sentences no longer appear among them.
- Hot Pepper and OMAKASE hours are shown by day, with the closing day that the page gives apart and the last orders.
- Tabelog shops that list closing dates show their week and those dates. Holiday hours are no longer mixed into the days before them.
- `高雄` and `仁川` alone now mean Kaohsiung and Incheon, and about 200 more city names are recognised in Chinese, Japanese, Korean and English.
- Readers of English, Japanese and Korean no longer get Chinese addresses and cuisines on cards for the US, Europe and other countries.
- Kinds of food that a platform names in English are shown in Chinese or Korean, and "Restaurant" is no longer called a cuisine.
- More shops abroad show their Google rating: a phone number with its country code now counts as the same number without it.
- Simplified Chinese text turns into the right Traditional characters in many more words.
- Taiwanese addresses that Google gives backwards, and Ikyu addresses that repeat the prefecture, are written properly.
- A link that opens a booking page is no longer called a menu, and one menu is linked once.

## [1.0.0] - 2026-12-29

First public release.

Summary (zh-TW): 第一個正式版本：在日本、韓國、台灣和美國找餐廳、比較平台、查空位與候補。
Summary (zh-CN): 第一个正式版本：在日本、韩国、台湾和美国找餐厅、比较平台、查空位与候补。
Summary (en): The first release: find restaurants, compare platforms, and check seats and waitlists in Japan, Korea, Taiwan and the US.
Summary (ja): 最初の正式版です。日本・韓国・台湾・アメリカのお店探し、サイト比較、空席確認とキャンセル待ちに対応しています。
Summary (ko): 첫 정식 버전입니다. 일본, 한국, 대만, 미국에서 식당을 찾고 플랫폼을 비교하고 빈자리와 대기를 확인할 수 있어요.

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
