#!/bin/sh
# Put the learned files on the food-trends branch. Never touches main and never rewrites history.
# Usage: publish_food_trends.sh <folder with food-trends-*.json> <new empty folder>
# A market that could not be learned has no file here, and its last one stays.
set -eu
learned=$1 folder=$2 branch=food-trends
if git fetch -q --depth 1 origin "refs/heads/$branch"; then
  git worktree add -q --detach "$folder" FETCH_HEAD
else
  # Only a branch that does not exist yet may start empty. Any other failure stops here.
  found=$(git ls-remote origin "refs/heads/$branch")
  [ -z "$found" ]
  git worktree add -q --detach --no-checkout "$folder"
  git -C "$folder" checkout -q --orphan learned
  git -C "$folder" rm -rq --cached . 2>/dev/null || true
fi
cp "$learned"/food-trends-*.json "$folder/"
git -C "$folder" add 'food-trends-*.json'
git -C "$folder" diff --cached --quiet && exit 0
git -C "$folder" -c user.name="github-actions[bot]" \
  -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -qm "Food trends, $(date -u +%F)"
git -C "$folder" push -q origin "HEAD:refs/heads/$branch"
