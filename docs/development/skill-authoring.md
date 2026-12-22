# Writing skill instructions

For anyone, human or AI, who edits `integrations/*/SKILL.md`, `FLOW.md`,
`DESIGN.md` or `references/`. The aim is that one behavior change is one edit.

## One owner per rule

| Content | Owner |
| --- | --- |
| Process: states, gates, order, what is forbidden | `FLOW.md` |
| The two-command recommendation, speed rules, and when to open another file | Muse `SKILL.md` |
| States 1-5 parameters: ordinary `recommend`, diet, preferences, manual handoff, error wording | `references/recommendation.md` |
| States 6-12 parameters: booking, waitlist, change, calendar, points, special cases | `references/booking.md` |
| How cards and the picker look | `DESIGN.md` |
| Food facts | `FOOD-KNOWLEDGE.md`, `FOOD-TOPOLOGY.*` |
| Command options | `--help`, never a copied list |
| How the program works inside | Code and `docs/architecture/` |
| Why something changed, tests on a device, measurements, dates | Git history or `docs/operations/` |

Everywhere else, name the owner instead of repeating the rule. One exception:
a Muse recommendation never opens `FLOW.md`, so `SKILL.md` carries States 0-5 in
short form, including how cards are shown.

**Is it process, parameter or look?** "Ask before cancelling" is process. "Use
`--status cancelled`" is a parameter. "The fee is red" is look.

## Before adding text

1. Search all skill files for the topic. If it exists, edit that place.
2. Check the code or `--help`. If the program already does it, the agent does not
   need the rule. If the text and the program disagree, find out which is right first.
3. If it is new, find the owner above and the section for that state. Add a section
   only when no existing one fits, and list it in the table at the top of the file.
4. Replace what the new rule makes obsolete in the same edit.
5. If a run must reach the text from `SKILL.md`, add or widen one row in its
   "When to read more" table. The row says when to open the file, not what it says.

## How to write it

- One rule per bullet, step or row, in the order the agent acts. At most 600 characters.
- State the action to take. Keep "never" for hard limits, paired with what to do instead.
- Give a reason only when it changes a decision.
- Give one example at most, in the user's language when it is something to say.
- Use short words. Someone reading in a second language should follow it at once.
- "Always" in `SKILL.md` holds rules for every request. A rule for one step goes with that step.
- Leave out names, dates and history. Add what failed on a device to `docs/operations/`.

**Before**: "**Never ask katakana (decided 2026-12-22): most users do not know it, so it
is never required, and if the name is not Japanese, then…"

**After**: "Katakana reading is never required. Generate it from the name's
pronunciation and show it in the final confirmation."

## Changing a design

Start with `DESIGN.md`: principles, tokens and layout per card. Change it, the template
and the test together. Its token tables must match `card.css` and the picker template.

## Tests

- `tests/test_skill_authoring.py`: file size, one rule per bullet, no rule written twice, named
  files and sections exist, no history. If a size limit is reached, move or cut text before raising it.
- `tests/test_design_spec.py`: token values match the code, text contrast, no new text under 11px.
- `tests/test_flow_contract.py`: the agreed process. Pin a rule in its owner only.
