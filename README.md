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

> “Recommend good sushi in Ginza.”

No date, party size, or budget is required to get recommendations. Just
say what you want to eat and where.

## Get started

Paste this repository link to your Muse and say **“install Tabetai”**:

    https://github.com/wayneclub/tabetai

Your Muse copies the skill files into its own custom skills. Nothing is
installed by running code from this repository, and your favorites,
waitlist, and booking data stay in your own Muse. Then start a new
conversation and ask for restaurants in your language.

Agents and developers: see [INSTALL.md](INSTALL.md) for the exact file
paths.

## What it does

- Ranked restaurant cards with photos, courses, prices, reviews, and
  published availability, plus a side by side comparison card.
- Honest ranking: rating, review count, value, distance, and your stated
  preferences, allergies, and dislikes.
- Guided booking on Tabelog's Japanese site after you confirm, with
  seat only as the default, non smoking seats, and cancellation and
  change terms stated before you agree.
- Change, cancel, waitlist, and favorites, handled in chat.
- User facing languages: Traditional Chinese, Simplified Chinese,
  English, Japanese, and Korean.

Tabelog is the only live provider. TableCheck is
[planned](docs/integrations/tablecheck.md). Claude Duet support is
coming soon and is not available yet.

## Limits and privacy

Public availability is preliminary, not a confirmed booking. Confirm
seats, final prices, fees, and cancellation terms on the official
booking page. Do not send passwords, one time codes, or payment details
in chat. Login and card entry happen only on Tabelog's official pages.

**Booking records are private even without a name on them** (number,
restaurant, date and time, party size, amounts, itinerary) and are
never uploaded to GitHub or anywhere public. Examples and tests use
entirely fictional data, and every push is scanned file by file before
it goes out.

Third parties: card hero photos are enhanced via the wsrv.nl image
proxy (the Tabelog image URL is sent there; no booking data). Google
Maps and Google Calendar links send the restaurant or event details to
Google only when you tap them. The Apple calendar button uses an .ics
file uploaded to Muse's built in file storage as a public link that
expires in about 48 hours, and anyone with the link can download it, so
your Muse asks for approval before uploading; the same .ics is always
attached in chat as a non expiring backup.

Tabetai is unofficial and not affiliated with Tabelog or Kakaku.com.
Public page changes can affect parsing. [MIT License](LICENSE).

## For agents and contributors

Start with [AGENTS.md](AGENTS.md) or [CONTRIBUTING.md](CONTRIBUTING.md).
[Architecture](docs/architecture/README.md) describes how to add a
provider or host. Developer docs and code are in English.
