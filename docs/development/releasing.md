# Releasing Tabetai

Versions are semantic (`vMAJOR.MINOR.PATCH`). **Releases are automatic.** Every day at 17:17 UTC the
[Release workflow](../../.github/workflows/release.yml) reads the commits since the last release:

| Commits since the last release | What happens |
| --- | --- |
| `fix`, `perf` or `revert`, no `feat` | Released the same day as PATCH |
| At least one `feat` | Released on Tuesday as MINOR, together with the fixes |
| `!` or `BREAKING CHANGE:` | Not released. An issue asks for a release by hand |
| Only other types | Nothing |

Only commits that change what an install gets count: `src/`, `integrations/`, `requirements.txt` and
`INSTALL.md`. The website is published on every push. A commit that `git revert` undid before its release
does not count either.

Each release also carries the install bundle `tabetai-muse-v<version>.tar.gz`
(built by `tools/build_skill_bundle.py --host muse` in the workflow): only the
files an install copies. The developer bundle uses only selected regular
Git-tracked install paths; stage new install files before building. Ignored
local data and linked source files are never copied. `INSTALL.md` downloads that asset, so installing
never clones the whole repository; releases from before the bundle fall back
to the source tarball's install paths.

Users hear only of releases: the update check and the default proactive-notice hook compare the installed `VERSION`
against the latest GitHub Release, never against `main`. So **a commit on `main` must be ready for users**.

## Choosing the number

- MAJOR: breaking changes (install layout, removed behavior users rely on).
- MINOR: new features or new countries/platforms.
- PATCH: fixes and copy changes only.

## Between releases

Add one line to `[Unreleased]` in `CHANGELOG.md` for each change that a user notices, in the same
commit as the change. Use plain words, under Added, Changed or Fixed. Leave out refactors. Check that
every line is true and that nothing private is in it. Never promise guaranteed seats or platform
partnerships.

Above those lines, keep one summary line for each language that covers everything in `[Unreleased]`.
`tests/test_release.py` fails while one is missing. The update question itself shows at most
three things that changed, so also keep the short lines it picks from — what was fixed and what
is new, items separated by `;`, most important first, in each language that has them:

```
Fixed (zh-TW): 牛肉麵搜尋更準；不會再因為重複的店失敗
New (zh-TW): 小卡顯示平均消費
Importance: important
```

`Fixed`/`New` lines are optional per language (the reader falls back to English, then to the
summary's first clauses, which is how older releases still read). `Importance: important` is
only for a release users should not sit on — a fix that affects booking or wrong results; it
makes the wording firmer, never compulsory. Being two minor versions behind does the same on
its own. The full list stays in the release notes, one link from the question.

The canonical changelog keeps all six languages. The generated GitHub Release page
shows English Summary, Fixed, New, Importance and English detail groups. Its raw
Markdown also includes the five non-English locales in an HTML comment, preserving
the original metadata lines for the installed update reader without a second request.
This metadata is public in the GitHub API; do not put secrets in it. The localized
website changelog is generated independently from the canonical changelog.
Formatting does not change version selection, the tagged commit or the install bundle,
and historical published releases are not rewritten.

```
Summary (zh-TW): 一句話講這版新增或修了什麼。
Summary (zh-CN): 一句话讲这版新增或修了什么。
Summary (en): One line on what this release adds or fixes.
Summary (ja): この版で増えた・直ったことを一文で。
Summary (ko): 이번 버전에 추가되거나 고쳐진 것을 한 문장으로.
Summary (es): Una línea sobre lo que esta versión agrega o arregla.
```

## What stops an automatic release

- A test fails.
- A change is due, but `[Unreleased]` lists nothing. The issue names the commits.
- `tools/compare_platforms.py` finds a platform that fails with the new code but works with the last
  release. A platform that fails with both changed by itself or is down, and does not stop the release.
- `main` moved during three attempts in a row.

An issue named "Automatic release stopped" gives the reason. The next release closes it. The comparison
does not cover free tables, bookings, cards or the order of results, nor a platform that refuses GitHub's
addresses. Run a few real searches yourself after changing those.

The run's summary page also names commits that did not change `CHANGELOG.md`, and says when the list changed
after the summary lines. Neither stops the release.

To pause automatic releases, disable the workflow: `gh workflow disable release.yml`.

## Releasing by hand

On GitHub open **Actions → Release → Run workflow** and choose the kind of change: `fix`, `feature` or
`breaking`. `auto` picks it from the commits and does not wait for Tuesday. `current` releases the number
already in `VERSION`: use it for the first release, or when the last step failed.
It reads the notes, tests and bundles the exact commit that wrote `VERSION`,
checks that this commit remains in remote main history, and tags that commit
without pushing its older HEAD. Later main changes belong to a later release. A kind other than `auto`
skips the platform comparison. `dry_run` checks everything and publishes nothing.

```sh
gh workflow run release.yml -f kind=auto -f dry_run=true
```

The workflow writes the version, runs every test, commits `Release vX.Y.Z` and only then publishes.
It then redeploys the website, whose [changelog page](https://tabetai.wayneclub.com/changelog/) shows the
date and summary line of every published version. If only that last step fails, run
`gh workflow run pages.yml`.
It stops before the commit when the notes are incomplete or a test fails. When `main` moved during the run,
it starts again from the new `main`, up to three attempts in all.

An install and an update take the newest `v*` tag, so users never get work from `main` that is not
released. A bad release is repaired with a new `fix` release: a published number is never used again.
