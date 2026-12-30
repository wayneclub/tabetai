# Releasing Tabetai

Versions are semantic (`vMAJOR.MINOR.PATCH`). **A release is cut only
when Wayne says to release** — never on a schedule, never per commit.
Between releases, work lands on `main` as usual and users are not
notified; the update check and the opt-in hook compare the installed
`VERSION` against the latest GitHub Release, so only a deliberate release
reaches users.

## Choosing the number

- MAJOR: breaking changes (install layout, removed behavior users rely on).
- MINOR: new features or new countries/platforms.
- PATCH: fixes and copy changes only.

## Between releases

Add one line to `[Unreleased]` in `CHANGELOG.md` for each change that a user notices, in the same
commit as the change. Use plain words, under Added, Changed or Fixed. Leave out refactors.

## Steps

1. Read `[Unreleased]`. Check that every line is true and that nothing private is in it. Never promise
   guaranteed seats or platform partnerships.
2. Add one summary line for each language to it. The update notice shows the line of the reader:

   ```
   Summary (zh-TW): 一句話講這版新增或修了什麼。
   Summary (zh-CN): 一句话讲这版新增或修了什么。
   Summary (en): One line on what this release adds or fixes.
   Summary (ja): この版で増えた・直ったことを一文で。
   Summary (ko): 이번 버전에 추가되거나 고쳐진 것을 한 문장으로.
   ```

3. Push to `main`. Run a few real searches, because the tests use no network.
4. On GitHub open **Actions → Release → Run workflow** and choose the kind of change:
   `fix`, `feature` or `breaking`. `current` releases the number already in `VERSION`: use it for the
   first release, or when the last step failed.

   ```sh
   gh workflow run release.yml -f kind=fix
   ```

The workflow writes the version, runs every test, commits `Release vX.Y.Z` and only then publishes.
It then redeploys the website, whose [changelog page](https://tabetai.wayneclub.com/changelog/) shows the
date and summary line of every published version. If only that last step fails, run
`gh workflow run pages.yml`.
It stops before the commit when the notes are incomplete, a test fails, or `main` moved during the run.

An install and an update take the newest `v*` tag, so users never get work from `main` that is not
released. A bad release is repaired with a new `fix` release: a published number is never used again.
