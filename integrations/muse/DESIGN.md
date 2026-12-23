# Tabetai card design

Read this when changing a card or the picker. To show a card, run its generator.
Templates, `card.css` and render functions in `lib/tabetai/presentation/muse/`
(`src/tabetai/presentation/muse/` in the repository) draw it the same way every time.
If this file and the code disagree, fix one of them in the same change.

`FLOW.md` State 5 owns how a card is shown and which options follow it.

## Principles

1. **One look.** Cards come from a generator, never from hand-written or restyled HTML.
2. **Decide at a glance.** Name, rating, price and the reason come first. Details open on tap.
3. **Say it once.** A fact appears in one place on a card. Explanations belong in chat.
4. **Honest.** Unknown stays unknown, in muted text. Red is for a known cost, rule or limit.
5. **No empty parts.** A block without real information is left out, with its title.
6. **Every language, every phone.** Five languages, light and dark, at 390px and 358px.

## Cards

| Card | Command | File |
|---|---|---|
| Recommendation | `recommend` | `recommend-card-N.html` |
| Compare | `compare` | `compare-card.html` |
| Favorites table | `favorite compare` | `favorites-compare.html` |
| Booking success | `success-card` | `booking-success-card.html` |
| Date, time and party picker | `picker` | `picker.html` |

## Tokens

`card.css` defines them. Use the token, never a new color value in a template.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--c-ink` | `#111` | `#f5f5f7` | Text |
| `--c-muted` | `#666` | `#b8b8bf` | Labels, unknown values |
| `--c-line` | `#e3e3e3` | `#48484d` | Borders |
| `--c-surface` | `#fff` | `#1c1c1e` | Card |
| `--c-soft` | `#f6f6f6` | `#2c2c2f` | Inner box |
| `--c-accent` | `#235c43` | `#7fd1a8` | Price, chosen course, selected slot, pick outline |
| `--c-accent-bg` | `#eef2ef` | `#173d2c` | Pick row, notes box |
| `--c-warn` | `#9a4a08` | `#ffb86b` | Caution text |
| `--c-warn-bg` | `#fdf0e2` | `#3d2a12` | Caution pill |
| `--c-bad` | `#c0392b` | `#ff9d94` | Known fee, rule or no online booking |
| `--c-hl` | `#f7e08a` | `#7a5b12` | Marker behind a strength |

- **Color**: black, white and gray with one green accent. Yellow is only the text marker,
  so best markers are neutral outlines. Orange belongs to the picker and the flame badge.
- **Text**: title 20, plan 16, body 14, small 12, price 24. Nothing new under 11px.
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
  photos, a 640 px main photo and 320 px for the rest, within 900 KiB per card file. A failed photo is left out and counted. Hiding a broken image is not a fix. No proxy.
- **Script**: only the heart, slot selection and the picker use JavaScript, through
  `window.hatchWidget.getState/setState`. Everything else opens with `<details>`.
- **Selectable text**: `user-select:text` on the card. Only controls opt out, so
  people can copy names, addresses and booking numbers.
- **Words**: fixed text comes from `strings.json` in all five languages. Restaurant names and
  addresses stay original. On two-call cards a changed menu label also shows its source.
- **No outside files**: no CDN, web font or remote script.

## Recommendation card

In this order:

1. **Photo**, 168px, tap opens the original. Rank top left, flame beside it from 500
   reviews. Rating top right. "Excellent" bottom left from 3.8. Without a photo, the rating moves to the meta line.
2. **Name** with the favorite heart on the right.
3. **Meta**: station, walking icon with minutes (80m a minute, red over 20), reviews rounded
   down to hundreds with "+". A budget goes here when there is no menu item.
4. **Summary** (摘要 / Summary / 要約 / 요약): one or two sentences, then pills with
   strengths first and cautions last. Tap to open the original excerpts. A strength
   has the yellow marker, a weakness is red.
5. **Recommended** (推薦 / Recommended / おすすめ / 추천): course in green, price, a
   note and short tags. The course is reference only, because booking is seat-only by default.
   The note covers over budget, meal, all-you-can-eat, allergy, raw, avoided food, service charge, view and vegetarian.
6. **Photo strip**, swipe sideways, without the main photo.
7. **Menu**, black button. 56px photo left, price left and labels right on the last line.
   Tabelog menu and official menu links side by side, underlined with ↗.
8. **Availability**, black button, only for places with online booking. One row per day with
   slot pills. The requested day is highlighted and the chosen slot is green.
9. **Details**: address (map link), phone (`tel:` with +81), access, booking, service charge,
   payment, house rules, warnings. Label left.
10. **Tabelog** outlined button.

- **No online booking** appears once, in the booking row, bold red.
- **Unknown card or cancellation terms** use 「是否需綁卡與取消規定，訂位時確認」 in
  muted text. It says whether a card is needed is still open, not that one is.
- **Cash only** appears once, in the payment row, red.
- **House rules** are red: no perfume, no pets, age limit, dress code, no outside food, no photos. Pets allowed is neutral.
- **All-you-can-eat** labels are 吃到飽, 喝到飽 or 吃喝到飽 in the card's language, never 放題 alone.

## Compare card

- Title and up to five rows. No date line, banner or note at the bottom.
- The pick has a green outline and pale background, nothing else.
- Photo fills the row height. Rank is a tab in its corner, radius `0 0 8px 0`.
- Score is a number with a small label, without a pill, so it is not mistaken for a tag.
  Colors: 85+, 75+, 65+, 55+ and lower use `--c-score-1` to `--c-score-5`. Missing is a muted dash.
- One meta line: rating, reviews, walk. Prices stay on the recommendation cards.
- Pills in order: best marker (one), value, tag (one), then cautions and "No online booking".
- Value is a word, from `price_value`: 80+ 極高, 60+ 高, 40+ 中, 20+ 低, lower 極低. Each has its own `--c-cp-*` colors.
- The reason wraps in full. It does not repeat "No online booking" or mention cash.

## Favorites table

It scrolls sideways with the label column fixed on the left. Cells wrap. A row with no data is left out.

## Booking-success card

1. **Header**: green gradient `--c-receipt-head`, "Booking confirmed", name, gloss and rating. Booking number
   top right, number only, no label text, never cut off, and not repeated below.
2. **Rows**: every row aligns identically, label left (84px) and value right. Long values wrap
   in the right column. Order: date and time, party and seating, booker, course, total, deposit, points to earn,
   cancellation, change policy, service charge, house rules, dining time, address, phone.
   - Cancellation, change policy, service charge and house rules are red, short phrases only.
     A new line in the value starts a new line on the card.
3. **Map**: black full-width button.
4. **Calendar status line only**, no buttons, links or downloads. Added: "Added to calendar" and the
   calendar name. Not added: a red line asking to pair the device and turn on calendar permission in
   Muse Settings > Devices.
5. **Notes**: pale green box, 12px. The cancellation fee is red.

There are no Cancel or Change buttons on the card. They did not work there, so they are chat options.

What was tried on a device: `docs/operations/muse-widget-limits.md` in the repository.

## Picker

Orange liquid glass. It only selects. `FLOW.md` State 7 owns how it is started and read.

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

## Multi-language layout QA

After changing a card, render it in zh-TW, zh-CN, en, ja and ko at 390px and 358px, light and
dark. Look for sideways overflow, squeezed columns and cut text.

- Pills wrap inside themselves: `white-space:normal`, `max-width:100%`.
- Labels keep 72px on recommendation cards and 84px on the success card. Shorten the
  translation instead of squeezing: "Cancellation", "Changes", "Score".
- Menu names stop at three lines with "…". The full name stays in `title`.
- Button text fits on one line at 358px in the longest language.

## Changing a design

1. Change the template or `card.css`, this file and the test together.
2. Run the layout QA above, then the full test suite.
3. Use invented data in tests and examples: `examples/booking-example.json`.
   Booking records are private, even with no name on them. Never commit one.

## Known exceptions

These are older than the rules above. Fix them when that part is next changed, and do not add more.

- Under 11px: "Score" label on the compare card (10px), two picker labels (10.5px).
- Under 36px: picker stepper buttons (28px), slot pills on the recommendation card.
- Under 4.5:1: white on orange and the weekend labels in the picker.
