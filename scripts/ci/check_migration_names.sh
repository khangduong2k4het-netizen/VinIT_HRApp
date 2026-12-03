#!/usr/bin/env bash
# Migration file names: the legacy 000NN_ files stay as they are; every new file is named
# YYYYMMDDHHMMSS_short_name.sql (UTC, as `supabase migration new` does), so two branches
# cannot pick the same number. Files are applied in filename order.
set -euo pipefail
dir="${1:-supabase/migrations}"
status=0
prefixes=()
for path in "$dir"/*.sql; do
  name=$(basename "$path")
  if [[ "$name" =~ ^000[0-9]{2}_[a-z0-9_]+\.sql$ ]] || [[ "$name" =~ ^20[0-9]{12}_[a-z0-9_]+\.sql$ ]]; then
    prefixes+=("${name%%_*}")
  else
    echo "::error file=$path::Migration name must be YYYYMMDDHHMMSS_short_name.sql (lower case, underscores): $name"
    status=1
  fi
done
dupes=$(printf '%s\n' "${prefixes[@]}" | sort | uniq -d)
if [[ -n "$dupes" ]]; then
  echo "::error::Two migrations share a prefix: $dupes"
  status=1
fi
exit $status
