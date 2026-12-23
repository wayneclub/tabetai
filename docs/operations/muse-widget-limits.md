# Muse widget limits: device record

What was tested on a real device, so nobody repeats it. The resulting rules live in
`integrations/muse/`: `DESIGN.md` (looks), `FLOW.md` (picker and calendar) and `SKILL.md` (showing cards).

## Calendar on the paired device, 2026-12-22

This is the only calendar path. Hosted .ics, the Google button, attachments and the
subscription feed were removed for one consistent path with less to maintain. The cost:
without a paired device or calendar permission there is no event.

| Tried | Result |
| --- | --- |
| `calendar.events.create` with an offset or `Z` in the times | Works, returns `calendar_name` and `item_id` |
| The same with a bare local time | Rejected, `invalid_argument` |
| `calendar.events.delete` with `targets_json` | Works in the same session |
| Creating while the Muse app is closed | `hitl_denied`, because the approval card cannot show |

## Calendar links, 2026-12-21 (no longer used)

| Tried | Result |
| --- | --- |
| Apple: https link to a hosted .ics, `target=_blank` | Works, opens the add-to-calendar flow |
| .ics attachment in chat | Works, opens the iOS preview with Add to Calendar |
| Google: https `calendar/render?action=TEMPLATE` link | Works, prefilled. Signed out, it asks for sign-in first |
| `webcal://` button or chat link | Blocked by the Muse app. It worked on 2026-12-20 |
| `ms-outlook://` as a link, `window.open` or `location` | Blocked |
| iOS share sheet | Opens, but has no Calendar option |
| `data:` link, JS Blob download | Blocked |
| Hosted redirect page | Did nothing |
| Outlook https link | Opens the web page, not the app, even in Safari |

## Widget bridge, 2026-12-22

| Tried | Result |
| --- | --- |
| `getState` / `setState` in the widget | Works |
| Agent reading state with `widget.state` or `muse.db` | Works, read only |
| Widget `fetch()` to external HTTPS | Blocked |
| Agent pushing to or observing the widget | Not available |
| Cancel and Change buttons inside the success card | Did not trigger reliably |

So a button inside a widget cannot start or observe the agent. Chat options do that.

## Images

Chat widgets load `<img>` early and leave an empty box when it fails, and `onerror`
never fires. Cards use CSS `background-image` with embedded bytes. Muse support
and payload limits for embedded images are not yet confirmed.
