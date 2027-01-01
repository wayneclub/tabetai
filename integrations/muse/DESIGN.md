# Tabetai card design

Read this when changing a card or the picker. To show a card, run its generator.
Templates, `card.css` and render functions in `lib/tabetai/presentation/muse/`
(`src/tabetai/presentation/muse/` in the repository) draw it the same way every time.
If this file and the code disagree, fix one of them in the same change.

This file covers looks only, not when a card is shown or which options follow it.

## Principles

1. **One look.** Cards come from a generator, never from hand-written or restyled HTML.
2. **Decide at a glance.** Name, rating, price and the reason come first. Details open on tap.
3. **Say it once.** A fact appears in one place on a card. Explanations belong in chat.
4. **Honest.** Unknown stays unknown, muted. Red is for a known cost, rule or limit.
5. **No empty parts.** A block without real information is left out.
6. **Every language, every phone.** Six languages, light and dark, at 390px and 358px.

## Cards

| Card | Command | File |
|---|---|---|
| Recommendation | `recommend` | `recommend-card-N.html` |
| Compare | `compare` | `compare-card.html` |
| Favorites table | `favorite compare` | `favorites-compare.html` |
| Booking success | `success-card` | `booking-success-card.html` |
| Date, time and party picker | `picker` | `picker.html` |
| Itinerary, one per day | `itinerary plan`, `itinerary show` | `itinerary-day-N.html` |

## Tokens

`card.css` defines them. Use the token, never a new color value in a template.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--c-ink` | `#111317` | `#f4f6f9` | Text |
| `--c-muted` | `#606876` | `#9da6b5` | Labels, unknown values |
| `--c-line` | `#e8e9eb` | `#31343a` | Borders |
| `--c-surface` | `#ffffff` | `#181b22` | Card |
| `--c-soft` | `#f5f6f8` | `#22262f` | Inner box |
| `--c-accent` | `#82642e` | `#d4b87c` | Price, chosen course, selected slot, pick outline |
| `--c-accent-bg` | `#f6f3ec` | `#2b2b2b` | Pick row, notes box |
| `--c-warn` | `#9a4a08` | `#ffb86b` | Caution text |
| `--c-warn-bg` | `#fdf0e2` | `#3d2a12` | Caution pill |
| `--c-bad` | `#b42318` | `#ff9d94` | Known fee, rule or no online booking |
| `--c-pos` | `#16a34a` | `#4ade80` | Seats, and rated reviews of a dish at 3.5 or more |
| `--c-neg` | `#dc2626` | `#f87171` | Full, and rated reviews below 3.5 |
| `--c-hl` | `#f3e4b8` | `#614d20` | Marker behind a strength |

- **Color**: black, white and gray with one champagne-gold accent. Pale gold is also the text marker.
  Green and red carry meaning only. Orange belongs to the picker.
- **Text**: title 20, plan 16, body 14, small 12, price 24. Prose min 12px, tags 10.
- **Space**: 16, 12, 8. **Radius**: card 18, box and button 12, pill 999.
- **Contrast**: text is at least 4.5:1 on its background in both themes.
- **Touch**: a new control is at least 36px high, with a visible pressed or selected state.
- **Theme**: surface, text and border read `--hatch-widget-*` first, with the values above as fallback.

## Building rules

- **Layout**: menu rows, compare rows and the success card use inline styles, because
  the widget can override classes. Width 100%, `border-box`, long names `min-width:0`
  and `overflow-wrap:anywhere`.
- **Icons**: inline SVG with width and height set inline. `icon(name)` in `common.py` draws the shared set.
- **Images**: CSS `background-image`, never `<img>`. `--embed-images` embeds up to five
  photos, a 640 px main photo and 320 px for the rest, within 900 KiB per card file. A failed photo is left out and counted, so paint
  photos as `<div role="img">`: the media pass knows no other form. Hiding a broken image is not a fix. No proxy.
- **Script**: the heart, day and slot selection, the picker (through `window.hatchWidget.getState/setState`), the photo pages,
  and share and copy (`share_button()`, `copy_button()`, `COPY_SCRIPT`). A tick shows only after a real copy. The rest is `<details>`.
- **Selectable text**: `user-select:text` on the card. Only controls opt out, so
  people can copy names, addresses and booking numbers.
- **Words**: fixed text comes from `strings.json` in all six languages. Show the venue name in the reader's language above the original sign when they differ. Keep the branch.
  Show the source address verbatim as a map link with a copy button on recommendations and receipts.
  Put a validated translation below the local line. Copy only the source.
  On itinerary meals it expands under the address label and is selectable without a script.
  Omit missing addresses. Keep comparison, favorites lists, platform choices and pickers compact. Show each translated dish above its source name.
- **Platform logos**: `platform_logo_html()`, from `platforms/*.webp` in this folder, with `logo_bg` and `logo_size` in
  `platforms.json`. A platform without a file shows its first letter.
- **No outside files**: no CDN, web font or remote script.
- **Shared helpers**: reuse `card.css` classes and `common.py` helpers such as `face_svg()`.
- **Accessibility**: a 2px accent focus ring, no motion under `prefers-reduced-motion`, `aria-label` on icon buttons and pictures, `flex: 0 0 auto` on fixed-size buttons.

## Recommendation card

In this order:

1. **Photos**, 186px, up to five, turning every 4 seconds until touched unless reduced motion is on. Use lossless WebP display copies on every slide. Tap opens the original. Rank top left. Top right the match score, or the
   rating when there is no score. A recommended course with a photo takes the fifth place.
2. **Name**, original sign directly below when different, then a verified branch if distinct. Share and heart on the right.
3. **Meta**: station or area and walk (80m a minute, red over 20). Next line pairs one cuisine on the left with the labeled price, menu range, price tier or missing price on the right. Let the price wrap on narrow screens.
4. **Figures**: rating, reviews (rounded down to hundreds with "+"), heat, spend per guest (none stated: no cell). A missing rating is said below. The line
   under them opens every platform's rating with logo and count. Google's row links to Maps and carries the share of 4 stars or more.
   Then centered honours and a two-line expandable introduction. Hide untranslated Japanese prose outside Japanese.
5. **Reviews** (評價): one or two sentences, strengths with the marker and weaknesses red, then pills by a smile and a frown, then what
   Google reviews mention. Tap to open the original excerpts.
6. **Must-order**: food left, drinks right, a bar per dish that reviews name, on every platform. With their ratings the bar splits
   into `--c-pos` and `--c-neg`. The rating is of the visit, so the legend says high-rated and low-rated, never "recommended".
7. **Course and menu**: the course with a gold edge and "Recommended" by its name, then its note. It is reference only, because booking is seat-only by
   default. The full menu opens below without repeating it, closed by the official and platform links. Row: photo 54px if any, title,
   description, then pills left and price right.
8. **Availability**, only for places with online booking: a calendar by week or month with a dot per day (`day_states`) and the times of the
   chosen day. Times come only from days that were read. An open day without times says to ask in chat.
   Gold `-30%`: `seat_offers`.
9. **Details**, icon and label left: booking, service charge, payment, rules, hours (short, readable ones only), warnings, access, address, phone.
10. **Platforms**: logos alone, centered, each a link.

- **No online booking** appears once, in the booking row, bold red.
- **Unknown card or cancellation terms** use 「是否需綁卡與取消規定，訂位時確認」 in muted text. It does not say a card is needed.
- **Cash only** is red in the payment row.
- **House rules** are red: no perfume, no pets, age limit, dress code, no outside food, no photos. Pets allowed is neutral.
- **All-you-can-eat** labels are 吃到飽, 喝到飽 or 吃喝到飽 in the card's language, never 放題 alone.

## Compare card

- Title with the area, share, then the verdict beside a gold line: facts the cards show, and why a place ranked above the pick was passed over.
- Up to five rows. The pick has a gold edge, tint and rank tab, nothing else. The name links to the place.
- The photo is 78px, flush left and as high as the row. Rank is a tab in its corner.
- Match score at the right: gold from 90, green from 80, else grey.
- One line: rating, walk, price. A range is short, `¥8k–10k`, and a budget text that is not one price or range gives way to the average. Over budget is red.
- Ratings, on this card and the recommendation card: the closed card shows one. Tabelog leads without a name; without it another platform
  takes its place under its own name, and Google only when nothing else has a rating. Google never affects the order.
  "No rating yet" needs a Tabelog page that was read and gives none; every other case is "not found".
- Pills, one shape: 22px, 12px/700, 13px line icon. Rows: honours (at most two) with value, strengths by a smile, cautions by a frown.
- Honours keep their source's identity: Michelin red, 50 Best Bars black-gold, champion gold, Tabelog Award metal gradients, 百名店 orange.
- Value is a word from `price_value`: 80+ 極高, 60+ 高 (both black), 40+ 中, 20+ 低, lower 極低. "Only n seats" needs a real count.
- The reason wraps in full. It does not repeat "No online booking" or mention cash.

## Favorites table

It scrolls sideways with the label column fixed on the left. Cells wrap. A row with no data is left out.

## Booking-success card

1. **Header**: a photo (`photo_url`) under a dark layer, or `--c-receipt-head`. Name, gloss, rating, share. Then the status (dot, label and
   bottom line: booked green, requested slate, changed amber, cancelled red) and the booking number with a copy button.
   The shared text never has the number, and a cancelled card has no share.
2. **Rows**: icon and label left (84px), value beside it, dashed lines between groups: visit, money, rules, place. Red is for cancellation, change
   and house rules, short phrases only. A new line in the value starts a new line on the card.
   Changed: the old value struck through before the new. Cancelled: the fee first, gold when it is free, and the visit muted.
3. **Maps**: Google and Apple, and in Korea also the `map_search` platforms. None when cancelled.
4. **Notes**: muted box, 12px, titled by the state.

Cancel and Change are chat options, never buttons on the card.

## Platform card

Name, visit, party stepper, calendar. Per platform: name, one pill at most, times, notes. Last: platforms not on sale, then one line for untold terms.

**Pill or note.** A pill is one short state that decides whether to book: on request, course required, full. Else a note (`info_note`): 12px, icon,
bold label, words, in the order time, meal, offers, limits, login, cancellation. A broken limit turns red. No sentence or evidence in a pill.

## Itinerary card

- **Header**: date with weekday, then the day number and the estimated travel time of the day.
- **Timeline**: time on the left (44px), what happens on the right. Sights and the hotel are muted text. The way between two stops is one small muted line.
- **Meal**: pale box with the meal in the accent color, name (link), one meta line (rating, station, price) and pills: who chose it, seats, then cautions.
- **Backups** open on tap, 36px high. An open meal is one muted line at the end.
- Conflicts and reasons belong in chat.

## Picker

Orange liquid glass. It only selects.

- **Panel**: max-width 388px, radius 32px, `blur(40px) saturate(1.9)`. Bright edge, soft shadow, warm and cool glow behind.
- **Header**: name, amber rating pill, one meta line. Round glass month buttons.
- **Calendar**: circular day cells. Sunday rose, Saturday sky. Past days (Japan time) faded and disabled.
  Today has an orange dot. The selected day is an orange gradient.
- **Time**: a button opens a glass popover above the full control row, with half-hour slots
  in three columns for lunch and dinner. It closes on a choice or a tap outside.
- **People**: stepper from 1 to 12. From 9 it shows the phone-booking hint.
- **Summary line**: the current choice, or "select a date first". There is no in-picker CTA, confirm view or spinner.
- Every change saves `{date, time, people}` and keeps the other keys.

Picker liquid-glass tokens, in `templates/picker.html`:

| Part | Light | Dark |
|---|---|---|
| Panel | `rgba(255,255,255,.68)` | `rgba(28,30,36,.64)` |
| Control, `blur(18px)` | `rgba(255,255,255,.62)` | `rgba(255,255,255,.06)` |
| Popover, `blur(36px) saturate(2)` | `rgba(255,255,255,.88)` | `rgba(34,37,46,.9)` |
| Edge | `rgba(255,255,255,.82)` | `rgba(255,255,255,.14)` |
| Selected day | `linear-gradient(135deg,#ff8a3d,#ff6314)` | same |
| Selected slot, today dot | `#ff6b1a` | same |
| Text on orange | `#2a1003` | same |
| Sunday | `#be123c` | `#fda4af` |
| Saturday | `#0369a1` | `#7dd3fc` |
| Rating | `#92400e` | `#fcd34d` |

## Multi-language layout QA

After changing a card, render it in zh-TW, zh-CN, en, ja, ko and es at 390px and 358px, light and
dark. Look for sideways overflow, squeezed columns and cut text.

- Pills wrap inside themselves: `white-space:normal`, `max-width:100%`.
- Labels keep 72px on recommendation cards and 84px on the success card. Shorten the
  translation instead of squeezing: "Cancellation", "Changes", "Score".
- Button text fits on one line at 358px in the longest language.

## Preview

`examples/muse-cards-preview.html` is the design reference: light and dark, 390px and 358px, invented data. The generators follow it, except the meal filter.

## Changing a design

1. Change the template or `card.css`, this file and the test together.
2. Run the layout QA above, then the full test suite.
3. Use invented data in tests and examples: `examples/booking-example.json`.
   Booking records are private, even with no name on them. Never commit one.
