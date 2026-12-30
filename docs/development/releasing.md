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

## Steps

1. Pull `main`; confirm the tree is the state to ship and relevant tests
   pass. Privacy-scan the diff (no real booking records, tokens, cookies).
2. Write the changelog entry in `CHANGELOG.md`: move `[Unreleased]` notes
   under `## [X.Y.Z] - YYYY-MM-DD`, grouped Added / Changed / Fixed.
3. Set `VERSION` (repo root) to `X.Y.Z`.
4. Commit (e.g. `Release vX.Y.Z`), push to `main`.
5. Tag and publish the GitHub Release on that commit:

   ```sh
   git tag vX.Y.Z && git push origin vX.Y.Z
   gh release create vX.Y.Z --title "Tabetai vX.Y.Z" --notes-file notes.md
   ```

6. Release notes must include one summary line per language — the update
   reminder shows the line matching the user's language:

   ```
   Summary (zh-TW): 一句話講這版新增或修了什麼。
   Summary (zh-CN): 一句话讲这版新增或修了什么。
   Summary (en): One line on what this release adds or fixes.
   Summary (ja): この版で増えた・直ったことを一文で。
   Summary (ko): 이번 버전에 추가되거나 고쳐진 것을 한 문장으로.
   ```

   Below the summaries, list the highlights in plain user language (no
   implementation terms). Never promise guaranteed seats or platform
   partnerships.
7. Verify: `releases/latest` returns the new tag, and an install from
   `main` carries the new `VERSION`. Users on older versions get the
   reminder on their next daily check (or via the opt-in hook, once per
   version); tapping "Update Tabi" reinstalls by plain file copy,
   preserving favorites, waitlist, and translations.
