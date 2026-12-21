# Claude Duet (coming soon)

> **Status: planned for a future release — not available yet.** Do not
> download or upload a Duet bundle for now; an older bundle, if present on
> the releases page, is not the current version. Use the Meta Muse install
> in [INSTALL.md](../../INSTALL.md). The notes below are maintainer
> preparation for the future launch.

Use the Claude account's Agent Skills feature to enable Tabetai for
restaurant research. Native Muse HTML widgets and reservation actions are
not part of this profile.

## Package and upload (maintainers)

When Duet launches, users will download the prebuilt bundle from the
releases page; building it is a maintainer step:

    python3 tools/build_skill_bundle.py --host claude-duet /tmp/tabetai
    (cd /tmp && zip -r tabetai-claude-duet.zip tabetai)

Choose a new bundle directory; the builder refuses to overwrite one. The
archive contains `tabetai/SKILL.md`, the CLI, and the shared code and assets.
Enable Skills and upload it using Claude's
[Skills setup](https://support.claude.com/en/articles/12512180-use-skills-in-claude).
[Claude Duet uses the skills in your Claude account](https://claude.com/resources/articles/claude-duet-waitlist-lifted).
Live lookups require Python 3.12+ and permitted network access. The repository
tests the bundle and CLI locally; verify account-specific behavior in Duet.

## Smoke test

Ask: “Recommend good sushi in Ginza.” Check that the skill starts
without asking for a date and uses public Tabelog sources. Ask about a returned
venue and confirm that it reuses the link. If the runtime or provider is
unavailable, state the limitation rather than inventing results.
