# Install Tabetai

Installation is **plain file copying only**. Do not run any installer or
build script from this repository to install the skill — no
`tools/install_muse_skill.py`, no `tools/build_skill_bundle.py`, and do not
execute the copied code as an install/verification step. Copy the files
below, and the skill is installed. Every file already exists in this
repo; install never creates or edits code. The code first runs when you actually
ask for restaurant recommendations.

Repository layout: shared code in `src/tabetai/`, host packaging in
`integrations/` (Muse; Claude Duet planned), docs in `docs/`, tests in `tests/`,
developer tools in `tools/`.

## Meta Muse (copy-only install)

Paste this repo link to your Muse and say "install Tabetai", or do the
same steps yourself:

```sh
rm -rf /tmp/tabetai-src && git clone https://github.com/wayneclub/tabetai.git /tmp/tabetai-src
mkdir -p ~/workspace/custom-skills/tabelog-booking/bin \
         ~/workspace/custom-skills/tabelog-booking/lib \
         ~/workspace/custom-skills/tabelog-booking/assets/tabi
cp /tmp/tabetai-src/integrations/muse/SKILL.md \
   /tmp/tabetai-src/integrations/muse/FLOW.md \
   /tmp/tabetai-src/integrations/muse/DESIGN.md \
   /tmp/tabetai-src/integrations/muse/FOOD-KNOWLEDGE.md \
   /tmp/tabetai-src/integrations/muse/FOOD-TOPOLOGY.md \
   /tmp/tabetai-src/integrations/muse/FOOD-TOPOLOGY.json \
   ~/workspace/custom-skills/tabelog-booking/
rm -rf ~/workspace/custom-skills/tabelog-booking/references
cp -R /tmp/tabetai-src/integrations/muse/references \
   ~/workspace/custom-skills/tabelog-booking/
rm -rf ~/workspace/custom-skills/tabelog-booking/lib/tabetai
cp -R /tmp/tabetai-src/src/tabetai \
   ~/workspace/custom-skills/tabelog-booking/lib/
cp /tmp/tabetai-src/LICENSE ~/workspace/custom-skills/tabelog-booking/
cp /tmp/tabetai-src/src/tabetai/calendar/feed.py \
   ~/workspace/custom-skills/tabelog-booking/bin/calendar_feed.py
cp /tmp/tabetai-src/integrations/muse/bin/tabelog.py \
   ~/workspace/custom-skills/tabelog-booking/bin/tabelog.py
cp /tmp/tabetai-src/integrations/muse/assets/tabi/*.svg \
   /tmp/tabetai-src/integrations/muse/assets/tabi/*.json \
   ~/workspace/custom-skills/tabelog-booking/assets/tabi/
```

That is the whole install:

- `SKILL.md`, `FLOW.md` (the canonical end-to-end process the agent must
  execute state by state), `DESIGN.md`, `references/`, `FOOD-KNOWLEDGE.md`, and
  `FOOD-TOPOLOGY.md` / `FOOD-TOPOLOGY.json` come from `integrations/muse/`.
- The Python package is copied as-is to `lib/tabetai/`.
- `bin/tabelog.py` is the ready-made launcher shipped in
  `integrations/muse/bin/` — copied, never written by hand; `bin/calendar_feed.py`
  is a copy of the calendar feed module.
- `assets/tabi/` holds Tabi mascot assets for the website/brand and
  Lottie-player surfaces (`tabi-bounce.json`). The skill does **not** send
  Tabi images or animations in chat (mobile gray-bubble rendering);
  see `FLOW.md` State 0.
- Nothing is executed, compiled, or downloaded beyond the clone, and no
  third-party packages are needed (Python 3.12+, standard library only).
  No MCP server is needed.
- Copying only these paths preserves existing favorites, waitlist, and
  booking data in your Muse. Updating is the same copy again.

Then start a **new conversation** (so the skill loads) and say e.g.
"Recommend good sushi in Ginza" in your language — no date, party size,
or budget required; if people/time are assumed, the summary says so.

## Claude Duet (coming soon)

Claude Duet support is planned for a future release and is **not available
yet**. Do not download or upload any Duet bundle for now — an older bundle,
if present on the releases page, is not the current version. Use the Meta
Muse install above.

## Source checkout (developers)

```sh
python3 tools/tabetai_cli.py --help
python3 -m unittest discover -s tests -v
```
