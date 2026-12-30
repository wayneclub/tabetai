# Install statistics (GA4)

Disclosed before install (website, README, INSTALL, privacy, Q&A) and in the
update notice for existing users. Default on, opt-out anytime ("turn off
stats" -> `stats off`, never sends again). No IP is collected or forwarded:
the client runs on the Muse VM, so its IP would identify a datacenter.
Country and device type are passed by the Muse host (`--country`,
`--device` on recommend; country from user timezone/language, never the
search market). Events: `install` once, `update` per version change, sent on
the first search and retried until the relay accepts; a version is recorded
only after acceptance. Params: version, lang, device_type, country,
install_source, plus a random UUID client_id for de-duplication. Never
searches, restaurants, bookings, accounts, or preferences.

Relay: `POST /stats` on the tabetai-pool Worker (`infra/pool/stats.mjs`),
strict allowlist validation, then GA4 Measurement Protocol. Secrets
`GA_MEASUREMENT_ID` / `GA_API_SECRET` live only in Cloudflare env.

## Verifying GA actually receives it

GA returns 2xx even for malformed Measurement Protocol events, so a 200 from
the relay proves nothing. Before release:

1. Send the same payload to the debug endpoint
   `https://www.google-analytics.com/debug/mp/collect?measurement_id=...&api_secret=...`
   and require `validationMessages: []`. Note the debug endpoint does not
   validate the api_secret, so this only proves payload shape.
2. Send one real event through the deployed relay with a fresh UUID, then
   confirm in GA4 DebugView / Realtime that `install` arrives with the
   custom dimensions. This also settles whether GA accepts a UUID-format
   `client_id` (undocumented): if the event does not appear, switch
   client_id to GA's `<random>.<timestamp>` shape and re-test.
3. Register version, lang, device_type, country, install_source as
   event-scoped custom dimensions, or reports will not show them.
