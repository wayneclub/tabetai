# Writing skill instructions

For anyone, human or AI, who edits `integrations/*/SKILL.md`, `FLOW.md`,
`DESIGN.md` or `references/`. The aim is that one behavior change is one edit.

## One owner per rule

| Content | Owner |
| --- | --- |
| The recommendation, how any card is shown, rules for every request, when to open another file | `SKILL.md` |
| Order, gates and limits after a pick (States 6-13) | `FLOW.md` |
| Where to search: nearby, sights, unknown or wider areas | `references/place.md` |
| The ordinary `recommend`, diet, preferences, manual handoff | `references/recommendation.md` |
| Selected restaurant menu viewing, local asset preparation, and Muse extraction | `references/menu.md` |
| Commands, fields and edge cases for booking, waiting, changes, points | `references/booking.md` |
| The greeting and its five examples, when only the name is called | `references/first-run.md` |
| What to offer when the chosen place is full | `references/full.md` |
| Favorites: saving, showing, sharing, taste, nearby, Google Maps | `references/favorites.md` |
| How a summary reads | `SUMMARY_STYLE` in `application/host/card_assist.py`, sent with every task |
| The itinerary draft, its command and its output | `references/itinerary.md` |
| Other platforms: what their fields mean, booking there | `references/platforms.md` |
| OpenTable through the host's connector: when, matching, booking, changes | `references/opentable.md` |
| RedNote (Xiaohongshu) food-note supplement | `references/rednote.md` |
| What to say when a command fails | `references/errors.md` |
| How cards and the picker look | `DESIGN.md` |
| From a wish to a cuisine, for an undecided user | `references/food-guide.md`. The guide command supplies supported search values |
| Food facts | one SQLite context via `food guide`; never load the full culinary asset |
| Command options | `--help`, never a copied list |
| How the program works inside | Code and `docs/architecture/` |
| Why something changed, tests on a device, measurements, dates | Git history or `docs/operations/` |

There are no exceptions: a rule is written once.

**Is it process, parameter or look?** "Ask before cancelling" is process. "Use
`--status cancelled`" is a parameter. "The fee is red" is look.

## Layers

A file may name only files in a lower layer, so there are no circles and a change below
never forces a change above.

```text
1  SKILL.md                               always read
2  FLOW.md                                read after a pick
3  references/ first-run, place, recommendation, full, favorites, platforms, booking, opentable,
               itinerary, errors
4  DESIGN.md (food guide is a runtime reference, not a separate culinary data file)
```

- Files in the same layer do not name each other. `SKILL.md` or `FLOW.md` opens both.
- A lower file may rely on what `SKILL.md` said, because it is always read first. It
  writes "show it like every other card", not the file name.
- Only `SKILL.md` and `FLOW.md` use state numbers. `FLOW.md` names `references/booking.md`
  sections by title in its "How" lines.
- No skill file names `docs/`, which is not installed with the skill.

Opening a file costs Muse one more round, so keep what most recommendations need in
`SKILL.md`. The size limits are ours, not Muse's, and live in
`tests/test_skill_authoring.py`: `SKILL.md` once reached 96 KB and every request paid for it.
When a file is full, move a topic to its owner or give it its own file, a layer and a table row.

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

- `tests/test_doc_structure.py`: layers, no circles, named sections exist, every file is reachable.
- `tests/test_skill_authoring.py`: file size, one rule per bullet, no rule written twice, named
  files and sections exist, no history. If a size limit is reached, move or cut text before raising it.
- `tests/test_design_spec.py`: token values match the code, text contrast, no text under 12px.
- `tests/test_flow_contract.py`: the agreed behavior. Pin a rule in its owner only.

If a real run deviates from a rule, fix the run or change the rule on purpose.
