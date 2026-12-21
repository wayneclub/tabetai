# Tabetai repository guide for coding agents

Tabetai is a Python project for Japanese restaurant discovery and reservation
research. Tabelog is the current provider. Meta Muse and Claude Duet are host
integrations. TableCheck is planned and ChatGPT Dot is paused.

- [README.md](README.md): product scope and installation.
- [Architecture](docs/architecture/README.md): module ownership and extension points.
- [Development](docs/development/README.md): naming, doc taxonomy, and tests.
- [Documentation index](docs/README.md): all guides.
- Runtime skills: [Muse](integrations/muse/SKILL.md) and
  [Claude Duet](integrations/claude-duet/SKILL.md).

Edit shared code under `src/tabetai/`. Add provider logic under
`providers/`, keep ranking in `domain/`, and wire providers and renderers at
the CLI boundary. Do not duplicate the core in host folders. Run
`python3 -m unittest discover -s tests -v` and `git diff --check`.
Stage a new skill bundle if any paths or assets changed.

Developer docs and comments are in English. Use sanitized fixtures and
never submit, change, or cancel real reservations during tests. Do not store
booking records or credentials in Git. Report host behavior and latency only
when measured. Use `main` for remote history; do not force-push.
