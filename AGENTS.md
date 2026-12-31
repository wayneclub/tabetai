# Tabetai repository guide for coding agents

Tabetai is a Python project for Japanese restaurant discovery and reservation
research. Tabelog is the default provider. TableCheck, Ikyu and Hot Pepper are
chosen with `--provider` or by URL (`providers/registry.py`). Meta Muse is the
host integration and ChatGPT Dot is paused.

- [README.md](README.md): product scope and installation.
- [Architecture](docs/architecture/README.md): module ownership and extension points.
- [Development](docs/development/README.md): naming, doc taxonomy, and tests.
- [Documentation index](docs/README.md): all guides.
- Runtime skill: [Muse](integrations/muse/SKILL.md).

Before adding a platform or changing cards, follow [Card integration](docs/architecture/card-integration.md) and extend the shared contract tests.

Before editing any skill instruction file under `integrations/`, read
[Writing skill instructions](docs/development/skill-authoring.md): each rule
has one owning file, and other files point to it.

Edit shared code under `src/tabetai/`. Add provider logic under
`providers/`, keep ranking in `domain/`, and wire providers and renderers at
the CLI boundary. Do not duplicate the core in host folders. Run
`python3 -m unittest discover -s tests -v` and `git diff --check`.
Stage a new skill bundle if any paths or assets changed.

Dependencies: `requirements.txt` is the complete third-party list for the
runtime code. Adding or removing a third-party import means updating
`requirements.txt` and INSTALL.md in the same change, then running
`python3 tools/check_requirements.py` (also covered by
`tests/test_requirements.py`). Never claim standard-library-only while a
provider needs a package — that is how Ikyu silently failed for installers.

Developer docs and comments are in English. Use sanitized fixtures and
never submit, change, or cancel real reservations during automated unit tests.
Live end-to-end reservation, change, or cancellation verification is permitted
only with explicit user approval and within strict limits (free-cancellation
window, seat-only or zero-fee plan, and immediate cancellation/cleanup once
verified). Do not store
booking records or credentials in Git. Report host behavior and latency only
when measured. Use `main` for remote history; do not force-push.

Keep docstrings, comments, test names, and developer docs strictly technical:
describe what endpoints, inputs, and behaviors the code uses without adding
speculative policy, `robots.txt`, permission, scraping, anti-bot, or
account-ban commentary. Only mention HTTP responses or challenge handling when
it is part of actual runtime logic or a contract test.

## Commit messages

- First line: `type(scope): summary`, in English. The scope is optional and lowercase. The summary says what changed and has no final period.
- Types that users notice: `feat`, `fix`, `perf`. Types they do not: `refactor`, `docs`, `test`, `build`, `ci`, `chore`, `style`. Use `revert` to undo a commit.
- For an incompatible change, put `!` before the colon and add a body line `BREAKING CHANGE: effect and what to do`.
- One commit does one thing. The body gives the reason. Never write only `update` or `fix bugs`.
- Write every Markdown file in English, except translations named for their language, text shown to users in their own language, and original names or quotes.

## Releases are automatic

What is on `main` reaches users without anyone's approval: `fix` and `perf` the same day, `feat` on Tuesday. Push only work that is ready for users.

- The commit type decides the version, so choose it by what users notice.
- In the same commit as a change that users notice, add its line to `[Unreleased]` in `CHANGELOG.md` and update all five `Summary (<lang>):` lines there. The tests fail while one is missing.
- Details: [Releasing](docs/development/releasing.md).

## Multi-AI collaboration: pull before every push

Multiple AIs and humans work on this repository in parallel, so the remote
`main` can move at any time. **Always pull before pushing — never push from
a stale local copy, and never overwrite another contributor's work.**

1. Before editing, pull/fetch the latest remote `main` (in a Git checkout:
   `git pull --rebase origin main`; without Git metadata, read the remote
   head and the current remote contents of every file you will touch).
2. If the remote head moved since your local base, reconcile first:
   re-read the changed files, re-apply your change on top of the newest
   version, and resolve conflicts by merging intent — never by blindly
   replacing a file with your older local copy.
3. Re-run the tests and the privacy scan after reconciling, on the merged
   result, not on your pre-pull copy.
4. Immediately before pushing, check the remote head again. If it changed
   since your pull, go back to step 1. A push that would discard or
   overwrite commits you have not seen is forbidden; force-push is always
   forbidden.
5. For snapshot-style pushes (no local Git history), compare each selected
   path against its last synced remote version and the current head;
   any divergence stops the push until reconciled.
6. `site/` in this repository is the source of truth for the website. Never
   replace `site/index.html` with a page exported from Muse or another tool:
   port the change into the current file, then run
   `python3 tools/check_site.py`. See `site/README.md`, "Syncing the page".
