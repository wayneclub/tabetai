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
6. **Every language, every phone.** Five languages, light and dark, at 390px and 358px.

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
| `--c-ink` | `#111318` | `#f2f4f8` | Text |
| `--c-muted` | `#5d6673` | `#9aa4b2` | Labels, unknown values |
| `--c-line` | `#dfe3ea` | `#323742` | Borders |
| `--c-surface` | `#ffffff` | `#14171d` | Card |
| `--c-soft` | `#f4f6f9` | `#1c212a` | Inner box |
| `--c-accent` | `#82642e` | `#d4b16a` | Price, chosen course, selected slot, pick outline |
| `--c-accent-bg` | `#f6f3ec` | `#2a2519` | Pick row, notes box |
| `--c-warn` | `#9a4a08` | `#fbbf24` | Caution text |
| `--c-warn-bg` | `#fdf0e2` | `#3d2a12` | Caution pill |
| `--c-bad` | `#b42318` | `#f97066` | Known fee, rule or no online booking |
| `--c-pos` | `#16a34a` | `#4ade80` | Must-order recommended mentions (`推薦`) |
| `--c-neg` | `#dc2626` | `#f87171` | Must-order mixed/reserved mentions (`保留`) |
| `--c-hl` | `#efe2bd` | `#614d20` | Marker behind a strength |

- **Color**: black, white and gray with one champagne-gold accent. Pale gold is also the text marker.
  Green and red carry meaning only. Orange belongs to the picker.
- **Text**: title 20, plan 16, body 14, small 12, price 24. Nothing under 12px.
- **Space**: 16, 12, 8. **Radius**: card 16, box and button 12, pill 999.
- **Contrast**: text is at least 4.5:1 on its background in both themes.
- **Touch**: a new control is at least 36px high, with a visible pressed or selected state.
- **Theme**: surface, text and border read `--hatch-widget-*` first, with the values above as fallback.

## Building rules

- **Layout**: menu rows, compare rows and the success card use inline styles, because
  the widget can override classes. Width 100%, `border-box`, long names `min-width:0`
  and `overflow-wrap:anywhere`.
- **Icons**: inline SVG with width and height set inline. Flame and walking 14px, heart 19px.
- **Images**: CSS `background-image`, never `<img>`. `--embed-images` embeds up to five
  photos, a 640 px main photo and 320 px for the rest, within 900 KiB per card file. A failed photo is left out and counted, so paint
  photos as `<div role="img">`: the media pass knows no other form. Hiding a broken image is not a fix. No proxy.
- **Script**: only the heart, slot selection, the picker (through
  `window.hatchWidget.getState/setState`) and the photo dots use JavaScript. The rest is `<details>`.
- **Selectable text**: `user-select:text` on the card. Only controls opt out, so
  people can copy names, addresses and booking numbers.
- **Words**: fixed text comes from `strings.json` in all five languages. Restaurant names and
  addresses stay original. On two-call cards a changed menu label also shows its source.
- **Platform logos**: `platform_logo_html()`, from `platforms/*.png` in this folder, with `logo_bg` and `logo_size` in
  `platforms.json`. A platform without a file shows its first letter.
- **No outside files**: no CDN, web font or remote script.
- **Shared helpers**: reuse `card.css` classes and `common.py` helpers such as `face_svg()`.
- **Accessibility**: a 2px accent focus ring, no motion under `prefers-reduced-motion`, `aria-label` on icon buttons and pictures, `flex: 0 0 auto` on fixed-size buttons.

## Recommendation card

In this order:

1. **Photos**, 178px, up to five to swipe, tap opens the original. Rank top left. Top right the match score, or the
   rating when there is no score. A recommended course with a photo takes the fifth place.
2. **Name** with the favorite heart on the right.
3. **Meta**: station, walking icon with minutes (80m a minute, red over 20) and price range. Without a range or a
   course, the lowest known budget. Then honours, and the shop's own introduction on one line, tap for all of it. It is left out
   when it is Japanese and the card is not.
4. **Figures**: rating, reviews (rounded down to hundreds with "+"), heat, and average spend only when a platform gives one.
   A missing rating is said below. The line under them opens every platform's rating with its logo and exact count.
   Google's row links to Maps and carries the share of 4 stars or more.
5. **Must-order**: food left, drinks right, a bar per dish with how many reviews praise it. A row with
   positive and negative counts splits into `--c-pos` and `--c-neg`. No reader supplies those yet.
6. **Summary** (摘要 / Summary / 要約 / 요약): one or two sentences, then pills with
   strengths first and cautions last, then what the newest Google reviews say and mention. Tap to open the original excerpts;
   Japanese ones stay as written. A strength has the marker, a weakness is red.
7. **Recommended course and menu**: the course with a gold edge, then its note (over budget, meal, all-you-can-eat, allergy, raw,
   avoided food, service charge, view, vegetarian). The course is reference only, because booking is seat-only by default. Other items open below and never
   repeat it. Every row: photo 54px left if there is one, full-width title, description, then pills left and price right.
   Official and platform menu links side by side with ↗.
8. **Availability**, black button, only for places with online booking. One row per day with
   slot pills. The requested day is highlighted and the chosen slot is gold.
9. **Details**: address (map link), phone (`tel:` with +81), access, booking, service charge,
   payment, house rules, warnings. Label left.
10. **Platforms**: logos alone, centered, each a link.

- **No online booking** appears once, in the booking row, bold red.
- **Unknown card or cancellation terms** use 「是否需綁卡與取消規定，訂位時確認」 in
  muted text. It says whether a card is needed is still open, not that one is.
- **Cash only** appears once, in the payment row, red.
- **House rules** are red: no perfume, no pets, age limit, dress code, no outside food, no photos. Pets allowed is neutral.
- **All-you-can-eat** labels are 吃到飽, 喝到飽 or 吃喝到飽 in the card's language, never 放題 alone.

## Compare card

- Title and up to five rows. No date line, banner or note at the bottom.
- The pick has a gold edge and tint and the "Top pick" label, nothing else.
- Photo fills the row height. Rank is a tab in its corner, radius `0 0 8px 0`.
- No recommendation score. The order and one "Top pick" label say it, and the box at the bottom gives the reason
  in facts the cards show. A place ranked above the pick is named with why it was passed over.
- One stat strip: rating, reviews, walk and average spend. On both cards a range is short, `¥8k–10k`,
  and a budget text that is not one price or range gives way to the average.
- Ratings, on this card and the recommendation card: the closed card shows one. Tabelog leads without a name;
  without it another platform fills the cell under its own name, and Google only when nothing else has a rating.
  Google never affects the order.
- Logos beside the name are the platforms that list the place.
- Only the recommendation card opens into every rating, and says there that Tabelog has none. The list is left out when Tabelog is the only one.
  That line says "no rating yet" when the Tabelog page was read and gives none, and "not found" in every other case.
  A place without any rating says so on the closed card.
- Pill system: one shape for every pill (at least 20px high, full radius, 12px/700, .5px border,
  13px line icon), identity colour per kind, labels localized to the chat language.
- Pill order: honours (at most two), best marker (one), value, feature (one), cautions,
  "No online booking"; at most four pills, the warning always kept.
- Honours keep their source's identity: Michelin solid red with the star-flower, World's/Asia's 50 Best Bars black-gold with a trophy,
  competition champion solid gold with a medal, Tabelog Award metallic gold/silver/bronze
  gradients, 百名店 solid Tabelog orange with a rosette.
- Other pills are neutral grey. Only the view and vegetarian icons are colored. Best markers carry a crown, value a coin.
- Value is a word, from `price_value`: 80+ 極高, 60+ 高, 40+ 中, 20+ 低, lower 極低.
- The reason wraps in full. It does not repeat "No online booking" or mention cash.

## Favorites table

It scrolls sideways with the label column fixed on the left. Cells wrap. A row with no data is left out.

## Booking-success card

1. **Header**: `--c-receipt-head`, venue name, gloss and rating, then a divider, the status (dot and label: booked green, requested slate, changed amber, cancelled red) left and the booking number right, never repeated below.
2. **Rows**: every row aligns identically, label left (84px) and value right. Long values wrap
   in the right column. Order: date and time, party and seating, platform, booker, optional guest contact (`guest_phone`, `guest_email`), course, total, deposit, points to earn,
   cancellation, change policy, service charge, house rules, dining time, address, phone.
   - Cancellation, change policy, service charge and house rules are red, short phrases only.
     A new line in the value starts a new line on the card.
3. **Map**: black full-width button.
4. **Notes**: muted box, 12px. The cancellation fee is red.

Cancel and Change are chat options, never buttons on the card.

## Platform card

Name, visit, then one block per platform: name left, seat state right (`--c-warn` for a request), and below in 13px
course, points, login and free-cancellation time. Platforms not open yet come last in 12px. No controls: the choice is a chat option.

## Itinerary card

- **Header**: date with weekday, then the day number and the estimated travel time of the day.
- **Timeline**: time on the left (44px), what happens on the right. Sights and the hotel are muted text. The way between two stops is one small muted line.
- **Meal**: pale box with the meal in the accent color, name (link), one meta line (rating, station, price) and pills: who chose it, seats, then cautions.
- **Backups** open on tap, 36px high. An open meal is one muted line at the end.
- Conflicts and reasons belong in chat, not on the card.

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

After changing a card, render it in zh-TW, zh-CN, en, ja and ko at 390px and 358px, light and
dark. Look for sideways overflow, squeezed columns and cut text.

- Pills wrap inside themselves: `white-space:normal`, `max-width:100%`.
- Labels keep 72px on recommendation cards and 84px on the success card. Shorten the
  translation instead of squeezing: "Cancellation", "Changes", "Score".
- Button text fits on one line at 358px in the longest language.

## Preview

`examples/muse-cards-preview.html` is the design reference: light and dark, 390px and 358px, invented data. The generators do not make its seat calendar,
share and copy buttons or row of map buttons yet.

## Changing a design

1. Change the template or `card.css`, this file and the test together.
2. Run the layout QA above, then the full test suite.
3. Use invented data in tests and examples: `examples/booking-example.json`.
   Booking records are private, even with no name on them. Never commit one.
