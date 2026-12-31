# Project and skill discovery

There are three separate paths. None automatically installs the skill.

1. **GitHub search**: use an accurate repository description and topics.
   Repository description (set manually in GitHub settings, the connector
   cannot change it): “Open-source restaurant finder and booking assistant for Muse. Compare ratings, free tables and prices across Tabelog, OpenTable, TheFork, Catchtable, Google Maps and more in 27 countries and regions, with waitlist watching and booking where supported.”
   Homepage: `https://tabetai.wayneclub.com/`
   Topics (set manually, at most 20): `muse-skill, agent-skills, ai-agent, restaurant-finder, restaurant-recommendations, restaurant-booking, waitlist, tabelog, tablecheck, omakase, opentable, thefork, resy, yelp, google-maps, catchtable, naver-map, wongnai, openrice, tripadvisor`.
   Words that people search for come first. A platform of a single country stays only when it is the main one there.
   Coverage is tiered and must stay honest: Japan, Korea, Taiwan and the US
   are the most complete. The other markets in `content/facts.json` use their
   local platforms, and other regions can still find and compare restaurants, with
   booking only where a local platform allows it. Never promise a booking.
   [GitHub uses repository topics for discovery](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/classifying-your-repository-with-topics).
   Do not advertise Dot or MCP as supported.
2. **Coding-agent navigation**: keep root `AGENTS.md` short and canonical.
   `CLAUDE.md` links to it instead of repeating instructions. Use the
   documentation index and descriptive file names for deeper navigation.
3. **Runtime skill activation**: provide the Muse `SKILL.md` with an
   explicit name and intent-based description. Mention restaurants worldwide,
   location, cuisine, menus, and preliminary availability instead of just the
   product name, with Japan, Korea, Taiwan and the US as the most complete
   regions. See the [Agent Skills discovery model](https://agentskills.io/home).

When releases are introduced, publish the complete Muse bundle from the same
tag. Pushing to `main` alone does not install or update host skills.
