#!/usr/bin/env bash
# Firestore indexes for the gallery query in storage_gcp.list_flows:
#   where author.verified == true [and meta.subject == s] [and meta.depth == d]
#   order by updated desc, __name__ desc          (__name__ = document id = flow id: the cursor tie-break)
# One composite index per filter combination, for the production collection and the test one (STORE_PREFIX=test_).
# Also exempts the flow body (a JSON string, up to ~900 KB) from single-field indexing.
# Idempotent: an index that already exists is skipped. Creation is async; pass --wait to block until all are READY.
#
# Usage: deploy/firestore_indexes.sh [--wait]        (PROJECT env overrides the project)
set -euo pipefail
PROJECT="${PROJECT:-berlinhack26ber-4184}"
COLLECTIONS=(wonderflows test_wonderflows)
FILTERS=("" "meta.subject" "meta.depth" "meta.subject meta.depth")

create() {   # create <collection> <extra equality fields...>
  local coll="$1"; shift
  local args=(--field-config=field-path=author.verified,order=ascending)
  for f in "$@"; do args+=(--field-config="field-path=$f,order=ascending"); done
  args+=(--field-config=field-path=updated,order=descending --field-config=field-path=__name__,order=descending)
  local out
  if out=$(gcloud firestore indexes composite create --project "$PROJECT" --database='(default)' \
             --collection-group="$coll" --async --quiet "${args[@]}" 2>&1); then
    echo "created  $coll: author.verified $* updated↓ __name__↓"
  elif grep -qi "already exists" <<<"$out"; then
    echo "exists   $coll: author.verified $* updated↓ __name__↓"
  else
    echo "$out" >&2; exit 1
  fi
}

for coll in "${COLLECTIONS[@]}"; do
  for extra in "${FILTERS[@]}"; do
    # shellcheck disable=SC2086
    create "$coll" $extra
  done
  gcloud firestore indexes fields update body --project "$PROJECT" --database='(default)' \
    --collection-group="$coll" --disable-indexes --async --quiet >/dev/null 2>&1 \
    && echo "body     $coll: single-field indexing disabled" || echo "body     $coll: exemption unchanged"
done

if [[ "${1:-}" == "--wait" ]]; then
  while gcloud firestore indexes composite list --project "$PROJECT" --format='value(state)' | grep -qv READY; do
    echo "waiting for indexes to be READY…"; sleep 20
  done
  echo "all composite indexes READY"
fi
