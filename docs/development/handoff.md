# Handoff of the module refactor

Written on 2026-12-29 for the agent that continues. Delete this file when step 8 is done.

## What the user asked

- A large refactor: more modular, less code, simpler steps. The quality of the final result may not
  drop, connection speed and returned data may only get better, and the limits of Muse count.
- The plan is [module-design.md](../architecture/module-design.md), eight steps. The last request was:
  "請依序執行以下步驟，然後停止", steps 4 and 5. Step 4 is done. Step 5 is not started.
- "現在都交給你改 其他agent 已停工 pooling 架構等應該也要一起優化": the whole project is open to change,
  and connection pooling was added to the work.
- The user writes Traditional Chinese.

## Where the code is

- Worktree `/Users/wayneclub/tabetai/.claude/worktrees/architecture`, branch `claude/architecture-layout`.
- `origin/main` is `42579e3`. Everything after it is local and not pushed. The user has not yet answered
  whether to push these commits. Earlier work was pushed with `git push origin HEAD:main` after "推上 main".
- The main folder `/Users/wayneclub/tabetai` still has 53 uncommitted entries from other agents. Commit
  `6ef332f` took that work over, and `domain/market_price.py` became `tools/market_price.py`. The folder
  itself was not touched, so it will conflict when `main` is pulled there.

| Commit | Content |
| --- | --- |
| `0bae67b`, `3c45077`, `5a11593` | Step 1: shared list workflow |
| `84f3d02` | The whole-project design |
| `e0c4a12` | Step 2: one disk cache |
| `f2cb64d` | Step 3: food retrieval and evaluation split, drafts moved to `editorial/` |
| `6ef332f` | Work taken over from the main folder |
| `392135c` | One connection pool |
| The commit with this file | Step 4: Naver, Catchtable, inline and Google Maps |

## Step 4 result

- 159 lines added and 504 removed in `src/`.
- 40,500 random cases with simulated answers, old against new: the same results, requests, headers and
  waits. The one difference is the text of a Catchtable error, which now also names `shop_ref`.
- A photo address that starts with `//` is now accepted for Naver and Catchtable, as for the others.
- Catchtable and inline never had a disk cache, and none was added.
- 1,906 tests passed.

## Step 5: what is left to do

Move platform facts into `providers/profiles.py`, then add a test that refuses a new platform name in
shared code. These places name platforms today:

| Place | Fact that the name stands for |
| --- | --- |
| `application/recommendation/publication.py:148` | Reviews can be mined for dishes |
| `application/recommendation/reading.py:108`, `135`, `141`, `337`, `364` | Dish pages are separate (Tabelog, Hot Pepper). Line 337 is Hot Pepper only |
| `application/recommendation/reading.py:16` | The only partner of its country is read early |
| `application/recommendation/reading.py:175` | Naver and inline with a Traditional Chinese reader |
| `presentation/muse/ratings.py:31` to `68` | Rating label by platform |
| `presentation/muse/recommendation.py:108` | Badge label and icon |
| `domain/venue_data.py:8` to `52` | Which facts a platform is trusted for |
| `commands/recommendation.py:136` | Booking partners of Korea |
| `application/integration/combined.py`, `providers/markets.py` | 11 and 17 lines with a name, not yet sorted |

- `application/`, `domain/` and `presentation/` may not import `providers`, so `commands/` passes the
  facts in. `tests/test_dependency_boundaries.py` checks this.
- Many lines use `"tabelog"` as the default for a row without a provider. That is a default, not a fact.
- `"omakase"` in `domain/context_fit.py` is a food word, not the platform.
- `markets.py` is itself the route table by country, so names belong there.

Steps 6 to 8 are in the plan. Step 6 can change what a search finds, so the user was told that it needs
their agreement before it starts.

## Not verified

- No real search was run after steps 3 and 4, the takeover or the pool. All checks used simulated answers.
- On 2026-12-29 Tabelog answered 403 to six requests of a timing script. That script used the HTTP client
  directly, so no pause was recorded. It is not known whether normal searches are refused too.
- The pool was measured only against a local TLS server.

## Waiting for the user

- Pushing the local commits to `main`.
- One line for `AGENTS.md`, shown to the user and not answered. Their own rules ask to see the text before
  a change to `AGENTS.md`, `CLAUDE.md` or a memory file:
  a list item that links `docs/development/code-standards.md` as "Code standards", then: "read before changing
  `src/tabetai/`. What to reuse, and rules for modules, functions and refactors."

## How to check

- `python3.14 tools/run_tests.py [test_file.py ...]` runs the tests in parallel without a network, in about
  25 seconds. The system Python is 3.9 and too old.
- `git push` runs the full suite in a hook.
- Comparison scripts are in `/private/tmp/claude-501/s/121861149008/scratchpad/`, and a restart can clear them:
  `four_equal.py <base> 1500` (step 4), `workflow_equal.py <base>` (step 1), `cache_equal.py` (step 2),
  `food_equal.py e0c4a12 120` (step 3) and `local_pool.py` (pool).
- An install is a plain copy of `src/tabetai`, and each Muse call is a new process. The import of
  `tabetai.cli` took 126 ms after the pool change, against 142 ms before.
