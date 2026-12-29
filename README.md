<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-stacked-dark.svg">
    <img src="assets/brand/logo-stacked.svg" alt="tabetai タベタイ" width="280">
  </picture>
</p>

<p align="center"><strong>English</strong> · <a href="README.zh-TW.md">繁體中文</a></p>

# Tabetai

Tabetai is an AI restaurant finder and booking assistant for Japan, built
for Muse. It recommends, compares, and books Tabelog restaurants in your
language.

Try the [interactive demo](https://tabetai.wayneclub.com/) to see how it works.

> “Recommend good sushi in Ginza.”

No date, party size, or budget is required to get recommendations. Just
say what you want to eat and where.

## Get started

Copy this to your Muse:

    Install Tabetai: https://github.com/wayneclub/tabetai. I understand this is external code that will later run in my Muse, and I approve installing it by plain file copying per INSTALL.md, installing the dependencies listed in INSTALL.md, and running read-only verification (--help / syntax compile).

Your Muse copies the skill files into its own custom skills. The sentence
above already includes your approval for that copy, for installing the
listed dependencies, and for a read-only check afterwards, so it should
not need to ask you again. Nothing is
installed by running an installer from this repository, and your favorites,
waitlist, and booking data stay in your own Muse. Then start a new
conversation and ask for restaurants in your language.

## What it does

- Ranked restaurant cards with photos, courses, prices, reviews, and
  published availability, plus a side by side comparison card.
- Honest ranking: rating, review count, value, distance, and your stated
  preferences, allergies, and dislikes.
- Guided booking on Tabelog's Japanese site after you confirm, with
  seat only as the default, non smoking seats, and cancellation and
  change terms stated before you agree.
- Trip itineraries: paste your plan, and it finds the shops you named, fills the
  open meals, orders each day, and says what does not fit.
- Change, cancel, waitlist, and favorites, handled in chat.
- A local list of your bookings (only in your own Muse, never
  uploaded), a reminder the day before each visit, and a heads-up
  before your Tabelog V points expire.
- User facing languages: Traditional Chinese, Simplified Chinese,
  English, Japanese, and Korean.

Tabelog is the default provider. TableCheck, Ikyu and Hot Pepper are chosen with `--provider` or by URL.
Use `recommend --also all` for combined discovery and `booking-check --also all`
to compare offers for a picked restaurant. Extra course reads require
`--next-batch --also-courses` on a combined run. Muse handles calendar actions.

With `TABETAI_ALLOW_CHROME=1`, a clean miss on all other sellers triggers a Google Maps reservation-link lookup in a temporary Chrome session. Set `TABETAI_MAPS_FALLBACK=0` to skip that extra wait. This applies only to direct `booking-check --also all` comparisons.

For optional offline food lookup, try `python3 tools/tabetai_cli.py food resolve --allow-draft --term 抹茶`. Draft relationships remain unverified.

## Limits and privacy

A few things to know before you book:

- Tabelog does not offer a public way for other apps to connect, so
  Tabetai reads its public pages. If Tabelog changes those pages, some
  information may stop showing until Tabetai catches up.
- The times and prices on the cards are a first look, not a promise.
  Your booking is only real once it is confirmed on Tabelog's official
  page, and the final price and cancellation rules there are the ones
  that count.
- You book with your own Tabelog account. When it is time to log in,
  you do that yourself on Tabelog's official page.
- If a restaurant asks for a card, you enter it yourself on Tabelog's
  official payment page. Never send your password, verification codes,
  or card details in chat.
- Your booking records are private. They are never uploaded to GitHub
  or anywhere public, and your favorites, waitlist, and local booking list stay
  in your own Muse.

Tabetai is an unofficial project and is not affiliated with Tabelog or
Kakaku.com. The technical details are in
[Privacy and third parties](docs/operations/privacy-and-third-parties.md).
[MIT License](LICENSE). The simplified Chinese character table comes from
[OpenCC](https://github.com/BYVoid/OpenCC) under the
[Apache License 2.0](src/tabetai/localization/locale/opencc-license.txt).

## Documentation

Developer and agent documentation lives in [docs/](docs/README.md).
