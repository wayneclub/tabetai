# Contributing to Tabetai

Start with the [architecture](docs/architecture/README.md) and
[development guide](docs/development/README.md). Keep changes scoped to the
owning layer, preserve the CLI and JSON contracts, and run the applicable
offline tests before pushing to `main`.

The repository keeps `main` as its only long-lived remote branch. Stage and
test local changes before pushing; do not force-push. Do not deploy a provider
or publish a host plugin merely because the source is merged.
