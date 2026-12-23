# Plain-HTTP booking: what is and is not possible

Researched and probed live (read-only, no reservation submitted) on
2026-12-22. Conclusion: everything up to the final confirmation can be
plain HTTP and fast; auth, card/3D Secure, and the final submit cannot
responsibly leave the user's browser.

## Verified live

| Step | Plain HTTP? | Evidence |
|---|---|---|
| Availability (dates, party sizes, times) | Yes, public JSON API | `GET /{locale}/booking/calendar/initial_vacancy`, `find_vacancy_date_with_status`, `find_vacancy_member_by_date`, `find_vacancy` with `rst_id`, `svd=YYYYMMDD`, `svps`, `plan_id`, `seat_only=true`. No login, no CSRF. `find_vacancy` returns each bookable time with its exact form URL. |
| Booking form pre-check (seat-only vs courses, plan ids, free-cancellation deadline) | Yes | `GET /{locale}/booking/form_course/new?member=&plan=none&rcd=&visit_date=&visit_time=` is server-rendered HTML, unauthenticated. |
| Auth step discovery | Yes (detection only) | Next step is `form_mail_auth_entries/new`: email verification-code login/signup forms (Rails `authenticity_token` CSRF), or SSO via `POST account.tabelog.com/auth/<provider>/begin` (LINE/Google/Apple/Yahoo!/X/Kakaku/d-account/au, OmniAuth). |
| Login-state check with the user's own cookie | Yes, read-only | Same handling as V-points lookup: cookie from `TABETAI_TABELOG_COOKIE`/`--cookie-file`, sent only to tabelog.com, never cached/stored/logged. Authenticated pages 302 to `/account/login` when the session is gone. |
| SSO / email-code login itself | No — browser | Provider consent, passkey/2FA, and the mail code are the user's acts on official pages. Automating credential entry is exactly what the skill forbids. |
| Card binding / 3D Secure | No — browser | Inbound bookings require a payment card (¥440/person system fee); card entry and issuer checks are user-only on official pages. Never in chat, never filled by the agent. |
| Final submit POST | Not shipped | Technically a Rails form POST (`authenticity_token` + `_tabelog_session_id` cookie), but: the session lives in the user's Muse browser and is not exportable to the CLI; Cloudflare bot management (`__cf_bm`) is present and the Japanese site already drops plain-HTTP clients (connection closed, vs inbound locales answering 200); post-auth form structure cannot be verified without submitting a real reservation, which tests must never do. A blind submit risks duplicate/failed bookings and account bans. |
| Change / cancel POST | Not shipped | Same session/CSRF/card constraints as submit. Availability for the new slot is plain HTTP (`booking-check`); execution stays in the background browser after second confirmation. |

## What shipped

`booking-check` (providers/adapters/booking.py): one plain-HTTP call chain —
vacancy JSON API → exact slot → form pre-check — returning bookable
times, the prefilled form URL for the chosen slot, seat-only/course
plan ids, the free-cancellation deadline, and whether auth is still
needed. Measured ~1.6s end to end for a live restaurant.

The browser step shrinks to: open `form_url` (slot/party/plan already
selected, no modal clicking) → user auth if needed → card/3D if
required → submit after the chat second confirmation. If the user is
already logged in in the Muse browser, that is one page, not a flow.

## Session cookie reuse

The Muse browser session cannot be read by the CLI, and the skill
never asks for cookies/passwords in chat. If the user explicitly
provides their own cookie file (as with `points`), it is used once,
read-only, to report login state — never stored, and never to submit,
change, or cancel.
