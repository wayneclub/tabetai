<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/logo-stacked-dark.svg">
    <img src="assets/brand/logo-stacked.svg" alt="tabetai タベタイ" width="280">
  </picture>
</p>

# Tabetai: Tabelog restaurant discovery and booking assistance in Japan

Tabetai is an open-source Agent Skill for finding Japanese restaurants on
Tabelog (食べログ) with Meta Muse. Compare restaurants, courses,
and prices, and check published availability. Muse can assist with booking
after you confirm. Claude Duet support is planned for a future release
(coming soon) and is not available yet.

Install by plain file copying from this repository (no release bundle
needed) and follow the setup guide for your host. No date or budget is required for
recommendations.

> “Recommend good sushi in Ginza.”

## Supported hosts

| Host | What to use it for | Get started |
| --- | --- | --- |
| **Meta Muse** | Ranked restaurant cards, comparison, and guided reservation workflow | [Install](INSTALL.md) |
| **Claude Duet** | Coming soon — planned for a future release, not available yet | [Claude Duet (coming soon)](docs/integrations/claude-duet.md) |

Tabelog is the only live provider. TableCheck is
[planned](docs/integrations/tablecheck.md). ChatGPT Dot is paused and is not
listed as a supported host.

## Install the skill

**Requirements:** Python 3.12+, standard library only, with permitted access
to public Tabelog pages. These skill bundles do not require a separate MCP server.

Installation is **plain file copying only** — no installer or build script
from this repository is run to install it.

**Meta Muse (copy-only install)**

Paste this repo link to your Muse and say "install Tabetai", or copy the
files yourself:

    rm -rf /tmp/tabetai-src && git clone https://github.com/wayneclub/tabetai.git /tmp/tabetai-src
    mkdir -p ~/workspace/custom-skills/tabelog-booking/bin \
             ~/workspace/custom-skills/tabelog-booking/lib
    cp /tmp/tabetai-src/integrations/muse/SKILL.md \
       /tmp/tabetai-src/integrations/muse/DESIGN.md \
       ~/workspace/custom-skills/tabelog-booking/
    rm -rf ~/workspace/custom-skills/tabelog-booking/lib/tabetai
    cp -R /tmp/tabetai-src/src/tabetai \
       ~/workspace/custom-skills/tabelog-booking/lib/
    cp /tmp/tabetai-src/LICENSE ~/workspace/custom-skills/tabelog-booking/
    cp /tmp/tabetai-src/src/tabetai/calendar/feed.py \
       ~/workspace/custom-skills/tabelog-booking/bin/calendar_feed.py
    cp /tmp/tabetai-src/integrations/muse/bin/tabelog.py \
       ~/workspace/custom-skills/tabelog-booking/bin/tabelog.py

Every file already exists in this repo — install is copy-only, no code
is written or run. See [INSTALL.md](INSTALL.md). Nothing is executed during install; the code
first runs when you ask for recommendations. Copying only these paths
preserves your existing favorites, waitlist, and booking data, and updating
is the same copy again.

**Claude Duet (coming soon)**

Claude Duet support is planned for a future release and is **not available
yet**. Do not download or upload any Duet bundle for now — an older bundle,
if present on the releases page, is not the current version. Use the Meta
Muse install above.

**Run from a source checkout (developers)**

    python3 tools/tabetai_cli.py --help
    python3 -m unittest discover -s tests -v

## For agents and contributors

Start with [AGENTS.md](AGENTS.md) or [CONTRIBUTING.md](CONTRIBUTING.md).
[Architecture](docs/architecture/README.md) describes how to add a provider
or host without moving the shared core. The [documentation index](docs/README.md)
covers conventions, [discoverability](docs/development/discoverability.md),
performance, and integrations.

Developer docs and code are in English. User-facing UI supports
`zh-TW`, `zh-CN`, `en`, `ja`, and `ko`; restaurant names stay original; course/menu names are shown translated.

## Limits and privacy

Public availability is preliminary, not a confirmed booking. Missing or
failed results do not mean sold out. Confirm seats, final prices, fees, and
cancellation terms on the official booking page. Do not send passwords,
one-time codes, or payment details in chat. User booking and favorite data
are not part of the repository. **Booking records are private even without a name on them** (number, restaurant, date/time, party size, amounts, itinerary) and are never uploaded to GitHub or anywhere public; examples and tests use entirely fictional data, and every push is scanned file by file before it goes out.

Good to know before your first booking: bookings default to **seat-only**
(the recommended course on a card is a reference, not booked unless you ask
to pre-book it); login is only needed when you actually book; change and
cancellation fees are stated before you confirm; after booking you get an
Apple/Google add-to-calendar choice plus an .ics attachment.

Third parties: card hero photos are enhanced via the wsrv.nl image proxy
(the Tabelog image URL is sent there; no booking data). Google Maps and
Google Calendar links send the restaurant/event details to Google only when
you tap them. The Apple calendar button uses an .ics file uploaded to
Muse's built-in file storage as a public link that expires in about
48 hours — anyone with the link can download it, so your Muse asks for
approval before uploading; the same .ics is always attached in chat as a
non-expiring backup. Passwords, sessions, and card numbers never pass
through this project.

Tabetai is unofficial and not affiliated with Tabelog or Kakaku.com.
Public-page changes can affect parsing. [MIT License](LICENSE).
