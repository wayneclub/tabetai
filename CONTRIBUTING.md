# Contributing to Tabetai

Start with the [architecture](docs/architecture/README.md) and
[development guide](docs/development/README.md). Keep changes scoped to the
owning layer, preserve the CLI and JSON contracts, and run the applicable
offline tests before pushing to `main`.

The repository keeps `main` as its only long-lived remote branch. Stage and
test local changes before pushing; do not force-push. Do not deploy a provider
or publish a host plugin merely because the source is merged.

When users will notice a change, add one line for it to `[Unreleased]` in
[CHANGELOG.md](CHANGELOG.md) in the same commit. Keep the five summary lines there up to date.
What is on `main` is released automatically: see [Releasing](docs/development/releasing.md).

Multiple AIs and humans contribute in parallel, so **always pull before
pushing**: fetch the latest remote `main` before editing and again
immediately before pushing. If the remote moved, reconcile on top of the
newest version (re-read changed files, merge intent, re-run tests) instead
of overwriting another contributor's work with a stale local copy. See
[AGENTS.md](AGENTS.md) for the full rule.
