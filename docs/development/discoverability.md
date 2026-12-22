# Project and skill discovery

There are three separate paths. None automatically installs the skill.

1. **GitHub search**: use an accurate repository description and topics.
   Suggested description: “AI Japanese restaurant finder and Tabelog
   booking assistant for Meta Muse — ranked cards, honest recommendations,
   guided reservations.” Suggested topics: `agent-skills`, `meta-muse`,
   `tabelog`, `japan-travel`, `japanese-restaurants`,
   `restaurant-reservations`, `ai-assistant`, and `python`.
   [GitHub uses repository topics for discovery](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/classifying-your-repository-with-topics).
   Do not advertise Dot, MCP, or TableCheck as supported.
2. **Coding-agent navigation**: keep root `AGENTS.md` short and canonical.
   `CLAUDE.md` links to it instead of repeating instructions. Use the
   documentation index and descriptive file names for deeper navigation.
3. **Runtime skill activation**: provide the Muse `SKILL.md` with an
   explicit name and intent-based description. Mention Japanese restaurants,
   location, cuisine, menus, and preliminary availability instead of just the
   product name. See the [Agent Skills discovery model](https://agentskills.io/home).

When releases are introduced, publish the complete Muse bundle from the same
tag. Pushing to `main` alone does not install or update host skills.
