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

- The card that compares booking platforms also lists one that has seats that day but does not show whether the asked time is free, last and marked as such.

### Fixed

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
- When some of the best places are closed at the asked time, the next ones on the list take their cards instead of leaving fewer. If the list runs out, places just under the usual rating fill in, and the result says so.
- `--prefer kids` (also family, 小孩, 아이) works like child_friendly, and a preference that is not understood is reported instead of dropped.
- A place with a table on sale at the asked time no longer says that its hours are unconfirmed.
- The favorites comparison names the platform of a rating that is not Tabelog's, and shows ratings and prices of places outside Japan.
- A shop whose weekly day off falls on January 1 to 3 counts as closed that day instead of leading the list as "hours not confirmed".
- A shop that is open 24 hours counts as open late at night.
- A search for lunch shows and compares lunch prices. It used to take the dinner budget, which made a good lunch look like poor value.
- Trip cards show the price range of the meal instead of only its lower end.
- A place that one platform lists with its hotel or area, such as "Chef Zone @ Tsim Sha Tsui", is no longer shown twice.
- Outside Japan the reason on a card names the platform and its score, such as "Rated 4.63 on OpenRice", instead of the "3.6+" that only fits Tabelog.
- "We do not accept vegetarians" and vegetarian menus cooked in bonito stock no longer count as vegetarian. The same goes for refusals of halal guests.
- The comparison no longer calls a place over budget when the course on its card fits the budget.
- A course sold on other dates only, such as 僅限12/28～1/3 or ～12/31止, is no longer recommended for another day.
- A single plate of sashimi is no longer the recommended plan of a hot pot place.
- A place that is never open at the asked hour, such as a lunch-only ramen counter in the evening, is left out on holidays and at the year end too.
- A place whose map listing gives hours for the asked day is no longer shown as "hours not confirmed".
- Chinese reviews on English and Korean cards stay whole instead of getting single translated words.
- A restaurant is no longer marked "lunch only" just because it lists a lunch menu.
- Dishes without a price on Kakao and CatchTable no longer show "-1 KRW".
- Hong Kong searches still answer when OpenRice asks for a verification: the other platforms get more time.
- A dinner is no longer called "within budget" because of one lunch dish, and lunch menus are not suggested for dinner.
- A place that the map lists as closed at the asked time no longer comes first.
- Tea merchants, supermarkets and other shops without meals are left out of Google results.
- 會席料理, 盛り合わせ, ブランチ and similar words are translated whole, not piece by piece.
- Words such as 醬汁, 肉汁 and 辛苦 in reviews and menus are no longer rewritten as 醬湯汁 or 辣苦.
- A card without a photo still shows its rank and match score.
- Seat times after midnight read 01:15 +1 instead of 25:15.
- Restaurants in Thailand no longer show "hours not confirmed" on Children's Day, which is not a day off.
- A dish that is not in the food list, such as 牛肉湯 or 흑돼지, puts places named after it first instead of any bar or hot pot place.
- A place found to be closed at the asked time says so on its card and is no longer the pick.
- 高雄 alone is understood as Kaohsiung for readers of Chinese.
- "Chili crab" is found in both spellings.
- Yelp photos on cards are sharp, and one photo is not shown twice.
- A Tabelog place far from any station no longer shows its cuisine as a station name.
- The comparison names awards in the reader's language.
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
