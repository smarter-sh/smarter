#!/usr/bin/env bash

# Validate AI-generated commit headers using Smarter's
# existing Commitlint configuration.
set -euo pipefail

if [[ ! -x node_modules/.bin/commitlint ]]; then
  echo "Commitlint is not installed." >&2
  exit 2
fi

# Require a Conventional Commits header before linting.
# This prevents ignored merge or release messages from
# being accepted as AI-generated suggestions.
header_pattern='^[a-z]+(\([^()]+\))?!?: .+$'

mapfile -t suggestions

if [[ ${#suggestions[@]} -eq 0 ]]; then
  echo "No AI suggestions received." >&2
  exit 1
fi

for suggestion in "${suggestions[@]}"; do

  if [[ ! "$suggestion" =~ $header_pattern ]] ||
     [[ "$suggestion" =~ [[:cntrl:]] ]]; then
    echo "Rejected: invalid suggestion format." >&2
    exit 1
  fi

  if ! printf '%s\n' "$suggestion" |
    node_modules/.bin/commitlint >/dev/null 2>&1; then
    echo "Rejected: suggestion failed Commitlint." >&2
    exit 1
  fi

done

# Publish suggestions only after every line passes.
printf '%s\n' "${suggestions[@]}"
