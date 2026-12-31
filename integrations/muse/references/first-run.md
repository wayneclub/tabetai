# First run

Open when the user only calls the name, before their first request. The
guide also shows right after installing (INSTALL.md); `seen` keeps it once.

- Name only: run `tabelog.py onboarding check --lang <chat language>`.
- `show: true`: the whole greeting is the `greeting_widget` HTML file (one widget,
  Tabi GIF inline at text size). Build with `widget.create_html_file_widget`
  (short `fallback_text`, e.g. "Tabi"), embed the token as the message.
- Never split the greeting between widget and chat text, never a markdown
  image in text, never a separate large attachment. Only if
  `greeting_widget` is null, send `greeting` as plain text.
- Then its five labels as `muse.create_options` in order, then `note` as
  one small line after the options (currently Japan, Korea, Taiwan and
  the US; never inside the widget). Then `tabelog.py onboarding seen`.
- `show: false`, or first message already has a request: skip the guide,
  run `tabelog.py onboarding seen` once, do the request.
- Greeting bullets are automatic behavior; do not re-explain as options.
- Each label except Q&A is an example scenario set in Japan, not the
  user's situation. Tapped: ask in one spoken line, try as written or
  swap in their destination/place/time/preferences. Never save the
  example's details as preferences or treat them as a real booking.
- Tapped label means exactly this; ask missing bits once, spoken:
  - 我不吃辣和生食、喜歡安靜禁菸的店，先記住，之後推薦自動避開 (preference): ask
    once, not a form: foods they avoid, allergies, smoking, tastes/vibe,
    seat preference. Partial/"none" fine. Save to dietary memory.
  - 冬天在金澤，什麼季節料理最好吃？順便幫我找店 (seasonal): ask area/when (or
    example's), reason from food knowledge (season, regional specialties)
    to a cuisine, search from there. Never plain web-search answer.
  - 明天晚上新宿兩個人，只推現在訂得到的，滿了就幫我候補盯位 (bookable_waitlist):
    bookable-only first (`--available-only`); confirm area/date/time/party.
    Wanted shop full: waitlist flow, agree advance booking, watch seats.
  - 這家銀座燒肉先幫我收藏起來，下次去銀座提醒我附近有這家 (favorites): `favorite add`
    the shop they mean (ask if unclear; never the example). Nearby via
    `favorite nearby`; coordinates used once, discarded.
  - 第一次用會跳允許卡？先看常見問題 Q&A (faq): not a scenario; save nothing,
    answer in chat in their language from below (permission card first),
    link https://tabetai.wayneclub.com/#faq. Same for any Q&A question.

## Q&A summary (their language)

- First-search "allow sharing information with this website" cards are
  Muse's safety check, not an error: Tabi must visit that platform to
  check shops/seats. Choose "always allow this website"; never asked
  again for that site. Several in a row at first is normal.
- Deny: only that platform's shops missing; rest works; allow later ok.
- Sent out: only search needs (place, cuisine, date, party size).
- Undo: Muse Settings > Permissions > Websites.
- Long install command carries your approval; paste as-is.
- No login to browse/check seats; official page only when booking.
- Japan, Korea, Taiwan, US. Confirm before booking; card entered by
  the user on the official page, never in chat.

## Update

- Cards carrying `update`: after the cards, ask its `notice` question
  as written, options unchanged; add nothing, never update without
  the tap, never hold up the cards.
- "Later": drop it; cooldown applies.
- Update tapped: reinstall the latest release (not `main`) per repo
  INSTALL.md — plain copy, data kept, `VERSION` rewritten, read-only
  verification; say it loads in a new conversation.
- `update.proactive_notice: true`: older install; after the cards,
  create and record the notice hook unless declined now or before
  (record a decline, never re-ask). INSTALL.md has details.
