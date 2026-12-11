#!/usr/bin/env bash
# Print `app=true` when a pull request changes anything beyond documentation.
#
# Usage: changed-paths.sh <event name> <base sha> <head sha>
#
# Documentation is Markdown anywhere, docs/, and the issue and pull request
# templates. A pull request that only touches those has nothing for the image,
# browser or backup jobs to test. Pushes (main) and any doubt print `app=true`,
# so the jobs run unless this script is sure they need not.
set -euo pipefail

event=$1
base=${2:-}
head=${3:-}

if [ "$event" != pull_request ] || [ -z "$base" ] || [ -z "$head" ]; then
  echo "app=true"
  exit 0
fi

# Three dots: the changes the pull request makes, not what main gained since.
if ! files=$(git diff --name-only "$base...$head" 2>/dev/null); then
  echo "app=true"
  exit 0
fi

while IFS= read -r file; do
  [ -n "$file" ] || continue
  case "$file" in
    *.md | docs/* | .github/ISSUE_TEMPLATE/* | LICENSE) ;;
    *)
      echo "app=true"
      exit 0
      ;;
  esac
done <<< "$files"

echo "app=false"
