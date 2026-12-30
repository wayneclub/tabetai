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

### Fixed

- Taiwan searches no longer look up Google Maps places a second time, so more cards show their Google rating, and Google's reviews and prices are waited for at most 8 seconds.
- Korean barbecue searches recognise Naver's own labels, so cafes and pizza places no longer stand above barbecue restaurants.
- An izakaya that also sells the asked dish no longer takes a card from a restaurant of that cuisine.
- A dish that is past its craze is no longer called popular in any country, even when it is above last year.
- A search for a dish on the rise in Taiwan, Korea or the US puts places that serve it first and says when nothing confirms it.
- Asking what is popular in Japan, or for a group or late-night dish there, works in every language instead of finding nothing.
- Someone with an allergy or a diet no longer gets unsuitable dish ideas such as chilli crab in Singapore or roast pork in Hong Kong: dishes in every country now list what they may contain.
- A diet noted as 素食, 清真 or 不吃牛 now counts, like "vegetarian" or "halal" did, and so do allergies to lamb, lobster, oysters or squid. "No seafood" covers shrimp and crab too.
- Hong Kong and Thailand give recommendations again. Every search there ended in an error.
- Macau, Kuala Lumpur, Hanoi, Bali, Istanbul and 16 more cities are known without naming the country.
- "All you can eat" searches in the local language in Korea, Taiwan, Hong Kong and Thailand, and what guests wrote counts as evidence.
- When Naver or Tabelog asks for a pause, a search in Muse goes on with the other sources, and an error names the right platform.
- Allergy warnings read menus in Korean, Thai, Vietnamese, French, Italian, Spanish, German and Portuguese, simplified Chinese and Taiwanese seafood names, and a platform's "Seafood" label.
- A search without a cuisine no longer puts bakeries and cake shops first for lunch or dinner.
- Reminders, watches and visit feedback follow the date at the restaurant, so a place in the United States is no longer a day early.
- When no known price fits the budget, Tabi says so first.
- The date picker shows the date and time of the restaurant's own country.
- A Tabelog search where no place reaches 3.6 shows the best ones instead of nothing.
- Food ideas understand rain, cold, birthdays, business dinners and brunch in five languages, and the greeting names more countries.
- The waiting list refuses a page that shows no seats, and errors say what to do next.
- Japanese cards show a restaurant's original Japanese name instead of its Chinese translation, and write stations in Japanese characters.
- Favorites keep the rating and price of places outside Japan, and every favorite command takes `--lang`.
- OpenRice's visitor check counts as a request limit: Tabi pauses and other platforms answer.
- Cards no longer show `<br />`, five-digit ratings, a street written twice, or a Chinese full stop after English.
- Kakao Map lists places named after the dish again (부산 돼지국밥, 제주 흑돼지), with their ratings.
- A Korean dish lists the places that serve it before cafes and grills of the same area.
- A search without a cuisine works for someone with a saved diet, allergy or wish instead of ending in an error.
- "All you can eat" and "not all you can eat" work in Muse again, and only places whose page shows it are listed.
- 吃素, 全素 and 蛋奶素 look for vegetarian places like 素食 does.
- The dish ideas say which dislikes could not be checked.
- Wishes such as late-night food, a group dinner or a date give local dishes in Thailand, Hong Kong, Singapore, China, France, Italy, Spain, Britain, Australia and Canada too.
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
- Districts, suburbs and tourist towns in about 40 countries (강남, 信義區, Santa Monica, Calgary) are known without naming the country, and "Naples, FL" is no longer taken for the city in Italy.
- Areas in Japan can be written in Simplified Chinese or Korean (涩谷, 하코네), and airports such as 關西機場 are found.
- Everyday words for food (烤肉, 早午餐, 한식, 고기, BBQ) find a cuisine at once, and a wish typed as a cuisine (素食, 吃到飽, 夜景餐廳) becomes the right condition. More wishes are read in Japanese, Korean and Simplified Chinese.
- English and Korean cards show a restaurant's own Japanese name instead of its Chinese translation, and Japanese, English and Korean cards name the kind of food in the guest's language.
- A trip plan outside Japan says that it is not supported instead of returning empty days.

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
