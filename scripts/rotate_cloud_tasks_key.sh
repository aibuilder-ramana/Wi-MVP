#!/usr/bin/env bash
# Rotates the wi-nudges-tasks service-account key (Cloud Tasks for
# reminders). Run yearly, or at once if the key may have leaked:
#
#   scripts/rotate_cloud_tasks_key.sh
#
# 1. creates a new key and sets it as NUDGES_CLOUD_TASKS_CREDENTIALS on
#    wi-super-root and wi-nudges-worker (both redeploy);
# 2. waits until both are running the new key;
# 3. deletes every older user-managed key of the account.
# The key is held only in a shell variable: never printed, never on disk.
# Needs gcloud (logged in as a project owner) and the railway CLI.
set -euo pipefail

PROJECT=wi-connector-508319
ACCOUNT="wi-nudges-tasks@${PROJECT}.iam.gserviceaccount.com"
SERVICES=(wi-super-root wi-nudges-worker)

old_keys="$(gcloud iam service-accounts keys list --iam-account "$ACCOUNT" --project "$PROJECT" \
  --managed-by user --format='value(name.basename())')"

key="$(gcloud iam service-accounts keys create /dev/stdout --iam-account "$ACCOUNT" --project "$PROJECT" 2>/dev/null \
  | python3 -c 'import json, sys; print(json.dumps(json.load(sys.stdin), separators=(",", ":")))')"
[ -n "$key" ] || { echo "key creation failed"; exit 1; }
new_id="$(printf %s "$key" | python3 -c 'import json, sys; print(json.load(sys.stdin)["private_key_id"])')"
echo "new key ${new_id:0:8}… created"

for service in "${SERVICES[@]}"; do
  railway variables --service "$service" --environment production --set "NUDGES_CLOUD_TASKS_CREDENTIALS=$key" >/dev/null
  echo "$service: new key set, redeploying"
done
unset key

for service in "${SERVICES[@]}"; do
  for _ in $(seq 1 60); do
    status="$(railway service status --service "$service" --environment production 2>/dev/null \
      | grep -oiE 'SUCCESS|FAILED|CRASHED' | head -1 || true)"
    [ "$status" = "SUCCESS" ] && break
    [ -n "$status" ] && { echo "$service: $status - old keys kept, fix and rerun"; exit 1; }
    sleep 10
  done
  [ "$status" = "SUCCESS" ] || { echo "$service: not running yet - old keys kept"; exit 1; }
  echo "$service: running with the new key"
done

for old in $old_keys; do
  [ "$old" = "$new_id" ] && continue
  gcloud iam service-accounts keys delete "$old" --iam-account "$ACCOUNT" --project "$PROJECT" --quiet >/dev/null
  echo "old key ${old:0:8}… deleted"
done
echo "done: ${ACCOUNT} has one key (${new_id:0:8}…)"
