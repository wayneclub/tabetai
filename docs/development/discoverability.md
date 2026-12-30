# Project and skill discovery

There are three separate paths. None automatically installs the skill.

1. **GitHub search**: use an accurate repository description and topics.
   Repository description (set manually in GitHub settings, the connector
   cannot change it): “Muse skill that compares real table availability, course prices and ratings across Tabelog, OpenTable, CatchTable and local platforms, watches sold-out restaurants for cancellations, and books for you in Japan, Korea, Taiwan, the US, Thailand, Hong Kong and Singapore.”
   Homepage: `https://tabetai.wayneclub.com/`
   Topics (set manually, at most 20): `muse-skill, agent-skills, restaurant-booking, waitlist, tabelog, tablecheck, ikyu, hot-pepper, omakase, opentable, resy, yelp, catchtable, naver-map, kakao-map, inline-booking, ifoodie, wongnai, openrice, tripadvisor`.
   Coverage is tiered and must stay honest: Japan, Korea, Taiwan and the US
   are the most complete; Thailand (Wongnai, Hungry Hub, Chope, Eatigo, Grab Dine Out), Hong Kong
   (OpenRice, Eatigo) and Singapore (Hungry Hub, Chope, Eatigo, Grab Dine Out) use their local
   catalogs; most other regions can still find and compare restaurants, with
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
