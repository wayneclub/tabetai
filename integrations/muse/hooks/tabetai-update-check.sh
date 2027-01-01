#!/usr/bin/env bash
# Tabetai update-notice hook (on by default; see INSTALL.md).
#
# Polls hourly but only ever wakes the agent in daytime (09:00-21:00
# local time), at most one GitHub read per local day, and only when the
# latest release's semantic version is newer than the installed VERSION
# and that version has not been announced yet (once per version). A
# release that lands at night is announced the next morning. Commits
# between releases never wake anyone. Every failure is silent. No
# secrets, no user data: the only request is one public GitHub read
# (the releases/latest redirect, so no API quota is spent).
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"

VERSION_FILE="$HOME/workspace/custom-skills/tabelog-booking/VERSION"
STATE_FILE="$HATCH_HOOK_STATE_DIR/last_notified"
CHECKED_FILE="$HATCH_HOOK_STATE_DIR/last_checked_day"

# The hook can outlive the skill. An install without VERSION still has the folder.
if [[ ! -d "${VERSION_FILE%/*}" ]]; then
  silent "Tabetai is not installed" '{"ok":true}'
fi

current=""
if [[ -f "$VERSION_FILE" ]]; then
  current="$(tr -d '[:space:]' < "$VERSION_FILE")"
fi
current="${current#v}"

# Daytime only: never wake anyone at night for an update. The hour and
# day overrides exist so tests can play the clock.
hour="${TABETAI_UPDATE_HOUR:-$(date +%H)}"
hour=$((10#$hour))
if (( hour < 9 || hour >= 21 )); then
  silent "outside daytime notice hours" '{"ok":true}'
fi
today="${TABETAI_UPDATE_DAY:-$(date +%F)}"
if [[ -f "$CHECKED_FILE" && "$(tr -d '[:space:]' < "$CHECKED_FILE")" == "$today" ]]; then
  silent "already checked today" '{"ok":true}'
fi

# The tag rides the releases/latest redirect; the GitHub API's shared
# unauthenticated quota must not be able to silence update notices.
if ! latest="$(curl --fail --silent --head --max-time 10 \
      -H 'User-Agent: tabetai-update-check' \
      'https://github.com/wayneclub/tabetai/releases/latest' 2>/dev/null \
  | tr -d '\r' \
  | sed -n 's|^[Ll]ocation: https://github.com/wayneclub/tabetai/releases/tag/v\([0-9]*\.[0-9]*\.[0-9]*\)$|\1|p' \
  | awk 'NR == 1 { print }')"; then
  latest=""
fi

if [[ ! "$latest" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  log "update check inconclusive" '{"ok":false}'
  silent "could not read latest release" '{"ok":false}'
fi

# A failed read/announcement retries on a later poll; dry runs record nothing.
record_checked() {
  if [[ "${HATCH_HOOK_DRY_RUN:-0}" != "1" ]]; then
    mkdir -p "$HATCH_HOOK_STATE_DIR"
    printf '%s\n' "$today" > "$CHECKED_FILE"
  fi
}

# Newer means strictly greater semantic version. An unparseable installed
# VERSION (pre-semver installs) counts as older than any release.
newer=0
if [[ "$current" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  IFS=. read -r c_major c_minor c_patch <<< "$current"
  IFS=. read -r l_major l_minor l_patch <<< "$latest"
  if (( l_major > c_major ||
        (l_major == c_major && l_minor > c_minor) ||
        (l_major == c_major && l_minor == c_minor && l_patch > c_patch) )); then
    newer=1
  fi
else
  # An unparseable VERSION is unknown, not arbitrary JSON payload text.
  current=""
  newer=1
fi

if [[ "$newer" != "1" ]]; then
  record_checked
  silent "already on latest release" "{\"current\":\"$current\",\"latest\":\"$latest\"}"
fi

notified=""
if [[ -f "$STATE_FILE" ]]; then
  notified="$(tr -d '[:space:]' < "$STATE_FILE")"
fi
if [[ "$notified" == "$latest" ]]; then
  record_checked
  silent "this version was already announced" "{\"latest\":\"$latest\"}"
fi

# Wire the observed version to the shared notice state before a wake. This
# records the correct Later target even when no search checked versions yet.
# It also honors notices-off and avoids a second notice for an in-chat update.
announce=(update announce --version "v$latest")
if [[ "${HATCH_HOOK_DRY_RUN:-0}" == "1" ]]; then
  announce+=(--dry-run)
fi
if ! decision="$(python3 "${VERSION_FILE%/*}/bin/tabelog.py" "${announce[@]}" 2>/dev/null \
      | python3 -c 'import json,sys; r=json.load(sys.stdin); print("wake" if r.get("recorded") is True and r.get("notify") is True else "silent" if r.get("recorded") is True else "retry")')"; then
  decision="retry"
fi
if [[ "$decision" == "retry" ]]; then
  log "update notice state could not be saved" '{"ok":false}'
  silent "could not record update notice" '{"ok":false}'
fi
record_checked
if [[ "$decision" != "wake" ]]; then
  silent "notice disabled or already shown" '{"ok":true}'
fi

# Dry runs must not consume the announcement.
if [[ "${HATCH_HOOK_DRY_RUN:-0}" != "1" ]]; then
  mkdir -p "$HATCH_HOOK_STATE_DIR"
  printf '%s\n' "$latest" > "$STATE_FILE"
fi

log "newer Tabetai release available" "{\"current\":\"$current\",\"latest\":\"$latest\"}"
wake "A newer Tabetai release is available on GitHub" \
  "{\"current\":\"$current\",\"latest\":\"v$latest\"}"
