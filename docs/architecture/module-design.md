# Module design and reduction plan

**Status:** proposal. Rules for new code are in [code standards](../development/code-standards.md).
Counts below were measured on 0bae67b, 2026-12-29.

## What is wrong, measured

The layers are sound: no import cycles, and `tests/test_dependency_boundaries.py` holds the directions.
The cost is inside the modules.

| Finding | Measure | Effect |
| --- | --- | --- |
| Shared code asks for a platform by name | 119 names in 31 files outside `providers/` | A new platform needs edits in shared files, and a missed one is silent. On 0bae67b `ratings.home` calls a Wongnai or OpenRice rating a Tabelog one |
| Each list platform rewrites the same workflow | `search`, `detail`, `enrich`, `gallery` and `menus` of eight adapters: 1,116 lines | A fix to paging, sorting or a rating floor is made up to eight times |
| Long functions | 16 of 2,477 pass 200 lines. `discover` has 743 and `enrich` 622 | Steps share dozens of local names, so they cannot be tested or changed alone |
| Copied text | About 25 repeated blocks, most under 15 lines | Small. Removing copies alone does not make the program much smaller |

Dead code is also small: a name scan found 11 unused definitions, 54 lines, some of them called by
the standard library. So the reduction comes from the first three rows, not from a cleanup.

## Target

### 1. A platform is facts plus differences

- **Facts** go in `providers/profiles.py`: rating label and scale, which facts it is trusted for,
  whether its dish pages are separate, whether its reviews can be mined for dishes. Shared code asks
  for the fact ("whose rating is this?"), never for the name. Layers that may not import `providers`
  receive the facts from `commands/`, as `provider_names` is passed today.
- **Workflow** is written once. A list platform supplies `fetch(query, page)` and `normalize(item)`.
  One shared module owns paging, duplicates, the rating floor, sorting and the limit.
- **Requests** use `transport/reading.py`, and shared field readers are in `clients/listing.py`. Built.

This is composition, not a base class: a platform with its own workflow, such as Tabelog or Ikyu,
does not use the shared one and nothing has to be overridden.

### 2. A recommendation is a line of small steps

`plan → discover → enrich → prepare → publish` exists. Inside each, a step becomes a function with
named inputs and one result, and state shared by several steps becomes one small object. Only
`reading.py` starts parallel reads. The other steps are plain functions that a test can call.

### 3. Entry points only route

`cli.main` becomes a table from a command to its function in `commands/`. Imports stay inside the
functions, because every Muse call starts a new process.

## Limits that Muse sets

| Limit | What the design does |
| --- | --- |
| Every call is a new process | No import of a platform that is not used. Warm import of `tabetai.cli` was 0.14 to 0.16 s and may not grow |
| The usual recommendation is two calls, and a detached run may stop between them | Keep the two-call flow, the files it leaves and the manual handoff |
| Files are copied, with Python 3.12+ and `curl_cffi` only | No framework, code generator or new dependency |
| Widgets cannot fetch, and a failed `<img>` leaves an empty box | Cards stay complete HTML with embedded images |
| Muse reads the JSON | Field names and meanings are a contract. Smaller code never changes them |

## Order

Each step is its own commit on `main`, with fewer lines of runtime code than before it.

| Step | Work | Can start |
| --- | --- | --- |
| 1 | Shared list workflow for iFoodie, OpenRice, Wongnai, Kakao, Yelp and Tripadvisor | Now |
| 2 | The same for Naver, Catchtable, inline and Google Maps | After the market rating work lands |
| 3 | Platform facts into profiles, then a test that refuses a new platform name in shared code | After the market rating work lands |
| 4 | Split `discover`, then `enrich`, one step at a time | After step 3 |
| 5 | Card sections, then the command table | After step 4 |

## Gate for every step

1. **Same results.** Run old and new code on the same inputs and saved answers, and compare output,
   requests, headers and errors. A difference is a bug or a separate, stated change.
2. **Same or fewer requests**, in the same order of priority, with the same pauses.
3. **Same or better speed.** Compare both source trees with `tools/benchmark_mixed.py`, alternating
   order. Look at the time to the decision, to the finished cards, and the warm import.
4. **Same data quality.** The same five places, and no field that was filled becomes empty.
5. The full test suite, and the built bundle run outside the checkout.

A step that fails a gate is reverted. Speed or quality improvements get their own commit and
measurement, so a gain cannot hide a loss.
