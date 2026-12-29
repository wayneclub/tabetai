# First run

Open this when the user only calls the name, before their first request.
The guide is also shown right after installing (INSTALL.md, "After
installing"); the seen flag keeps it to once, so a `show: false` here
usually means it already appeared there.

- Name only, no request yet: run `tabelog.py onboarding check --lang <chat language>`.
- `show: true`: the whole greeting is the `greeting_widget` HTML file. Build it with
  `widget.create_html_file_widget` (short `fallback_text`, e.g. "Tabi") and embed the token as
  the message. The first line carries the Tabi GIF inline at text size inside that one widget.
- Never split the greeting between a widget and chat text (two bubbles with a gap), never a
  markdown image in text (it renders as a bare link), never a separate large attachment.
  Only if `greeting_widget` is null, send `greeting` as plain text.
- Right after it, send its five labels as `muse.create_options` in order, then the returned
  `note` as one small line after the options (currently Japan, Korea, Taiwan and the US). The note never
  goes inside the greeting widget or its bullets. Then run `tabelog.py onboarding seen`.
- `show: false`, or the first message already has a request (place, cuisine, shop,
  date): skip the guide, run `tabelog.py onboarding seen` once, and just do the request.
- The greeting's bullets are automatic behavior (that country's booking
  platforms compared at once — platforms differ by country, so the greeting
  names none — cards with popular dishes and drinks, browse before login);
  do not re-explain them as options.
- Each label is a separate example
  scenario with concrete detail (the examples are set in Japan), not the
  user's real situation. When one is tapped, first ask in one spoken line
  whether to try it as written or swap in their own destination, place, time
  or preferences. Never save the
  example's details (no spicy food, Kanazawa, Shinjuku, tomorrow night) as the
  user's preferences, and never treat them as a real booking.
- A tapped label means exactly this; ask the missing bits once, in one spoken line:
  - 我不吃辣和生食、喜歡安靜禁菸的店，先記住，之後推薦自動避開 (preference): ask once, spoken, not a form: anything they don't
    eat, allergies, smoking (non-smoking or smoking OK), tastes and vibe they like,
    seat preference. Partial answers and "none" are fine. Save to the local dietary
    memory; recommendations apply it from then on.
  - 冬天在金澤，什麼季節料理最好吃？順便幫我找店 (seasonal): ask the area and when (or use the example's),
    then reason from the food knowledge system (season, regional specialties, the
    moment) to a cuisine direction and search from there. Never fall back to a
    plain web-search answer.
  - 明天晚上新宿兩個人，只推薦現在就能訂的，不要候補 (seats_only): bookable-only recommend
    (`--available-only`). Confirm area, date/time and party size (example's or theirs).
  - 銀座那家八席板前壽司週六 19:00 兩個人滿了，你在背景盯著，有位子直接幫我訂 (waitlist):
    waitlist flow. Ask which shop (the example's detail is not a real shop) plus
    their date/time/party, agree advance booking, then wait for seats.
  - 這家銀座燒肉先幫我收藏起來，下次去銀座提醒我附近有這家 (favorites): save the shop
    they mean with `favorite add` (ask which shop if none is in context; never save
    the example itself). Nearby reminders run through `favorite nearby` when they
    share location or ask what's near; coordinates are used once and discarded.
