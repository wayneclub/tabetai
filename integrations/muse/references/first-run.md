# First run

Open when only the name is called; also shown after installing.

- Name only: `tabelog.py onboarding check --lang <chat language>`.
- `show: true`: whole greeting is the `greeting_widget` HTML file
  (one widget, Tabi GIF inline at text size) via
  `widget.create_html_file_widget` (short `fallback_text`, e.g. "Tabi");
  embed its token. Never split it, no markdown image or large
  attachment. Null widget: send `greeting` as text.
- Then its five labels as `muse.create_options` in order, then `note`
  as one small line after them (Japan, Korea, Taiwan, US; never inside
  the widget). Then `tabelog.py onboarding seen`.
- `show: false` or a first request already: skip the guide, run
  `tabelog.py onboarding seen` once, do the request.
- Greeting bullets are automatic; never re-explain as options.
- Each label except Q&A is an example in Japan, not the user's
  situation. Tapped: ask in one spoken line, as written or swap in
  their destination/time/preferences. Never save the details.
- Tapped labels mean this; ask missing bits once, spoken:
  - 我不吃辣和生食、喜歡安靜禁菸的店，先記住，之後推薦自動避開 (preference):
    ask once, not a form: avoidances, allergies, smoking, vibe, seats.
    Partial/"none" fine. Save to dietary memory.
  - 冬天在金澤，什麼季節料理最好吃？順便幫我找店 (seasonal): ask area/when (or
    example's), reason from food knowledge to a cuisine, search from
    there. Never plain web-search answer.
  - 明天晚上新宿兩個人，只推現在訂得到的，滿了就幫我候補盯位 (bookable_waitlist):
    bookable-only first (`--available-only`); confirm area/date/time/
    party. Shop full: waitlist flow, agree advance booking, watch.
  - 這家銀座燒肉先幫我收藏起來，下次去銀座提醒我附近有這家 (favorites):
    `favorite add` the shop they mean (ask if unclear). Nearby via
    `favorite nearby`; coordinates used once, discarded.
  - 第一次用會跳允許卡？先看常見問題 Q&A (faq): save nothing, answer in
    their language from below (permission card first), link
    https://tabetai.wayneclub.com/#faq. Same for any Q&A question.

## Q&A (their language)

- First-search "allow sharing information" cards are Muse's safety
  check, not an error: Tabi visits that platform to check shops/seats.
  Choose "always allow this website"; never asked again. Several in a
  row at first is normal.
- Deny: only that platform's shops missing; allow later ok.
- Sent out: search needs only (place, cuisine, date, party).
- Undo: Settings > Permissions > Websites.
- Long install command carries your approval; paste as-is.
- No login to browse/check seats; official page only to book.
- Japan, Korea, Taiwan, US. Confirm before booking; cards entered on
  the official page, never in chat.

## Update

- `update` with `remind: true`: after the cards, ask its `notice` as
  written, options unchanged; never update without the tap or hold up
  the cards. `small_notice: true`: small line only, say nothing.
- "Later": run `tabelog.py update later --lang <chat language>` to
  record it, then drop it. On `ask_disable: true`, ask
  `ask_disable_text` once, options unchanged; keep runs
  `update notices on`, stop removes the hook, runs `update notices off`.
  Either answer is final.
- Update tapped: reinstall latest release (not `main`) per INSTALL.md
  — back up first, plain copy, data kept, `VERSION` rewritten,
  read-only verification; failure restores backup, old version stays.
  Refresh notice hook per INSTALL.md, never recreate one turned off.
  Success: reread the new entry file, flow and references in use
  before replying, continue this chat: updated, keep chatting, plus
  first `highlights` item. New conversation only if the new flow
  cannot carry this chat's state; say why.
- `update.proactive_notice: true`: older install; after cards,
  create/record hook unless declined (record, never re-ask).
  INSTALL.md has details.
