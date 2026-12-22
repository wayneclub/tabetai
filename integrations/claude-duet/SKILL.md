---
name: tabetai
description: Find and compare restaurants in Japan from Tabelog, interpret nearby stations and cuisine preferences, and check preliminary availability. Use for Japanese restaurant recommendations, menus, and reservation research.
---

# Tabetai for Claude Duet

Run the bundled `bin/tabelog.py` with Python 3.12+ in an authorized execution
environment. Start when a user gives a place in Japan and a dining request.
Do not require a date, time, party size, or budget for recommendations.
Carry forward existing constraints and ask only for details the current task needs.

- Use `recommend` for ranked discovery with a verified Tabelog area and a
  cuisine keyword or genre. Read `recommend-summary.json` from a clean private
  output directory, preserve its ranking, and cite public restaurant links.
  Do not present a distant restaurant as adjacent to a landmark or assume the
  host can display Muse-specific widgets.
- Use `detail` for selected venues and `vacancy --url ... --date YYYY-MM-DD
  --time HH:MM --people N` for a specific slot in Japan time. A missing,
  nearby-only, or failed result is not proof of no seats.
- If Python, network access, or provider data are unavailable, report that.
  Do not claim a successful lookup or booking without evidence or copy
  customer reviews verbatim.
- This profile is read-only. Do not collect credentials or submit, change,
  or cancel a booking. Refer the user to an official venue page for transactions.

- For undecided users, reason over `FOOD-KNOWLEDGE.md` and `FOOD-TOPOLOGY.md`/`FOOD-TOPOLOGY.json` (same folder): place + season/festival + live weather incl. dry/humid + Japan-time meal time （早上/中午/下午/晚上/宵夜） + context/taste; prune rejections and dishes not served at that meal time — counter omakase/kaiseki （板前） have no late-night （宵夜） seating, offer booking tomorrow lunch/dinner plus a late-night alternative tonight; walk-in-only/queue shops can never be promised a seat or wait time. Reply warmly in one human sentence plus one question, never recite facts or mention the graph.
