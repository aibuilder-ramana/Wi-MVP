#!/usr/bin/env bash
# Waits until Railway reports every named service's deployment live.
#
#   scripts/wait_for_deploy.sh "<message given to railway up -m>" service...
#
# The message identifies this deploy, so an earlier deployment of the same
# commit is not mistaken for it. Fails as soon as one service fails or
# crashes, and after DEPLOY_WAIT_SECONDS (900). A service with a healthcheck
# path set in Railway is only SUCCESS once that check passes.
set -euo pipefail
message="$1"; shift
[ $# -gt 0 ] || { echo "no services to wait for" >&2; exit 2; }
deadline=$(( $(date +%s) + ${DEPLOY_WAIT_SECONDS:-900} ))
pending="$*"

# The status of the deployment carrying our message, or NOT_YET.
state_of() {
  railway deployment list --service "$1" --environment production --json \
    | python3 -I -c '
import json, sys
mine = [d for d in json.load(sys.stdin) if sys.argv[1] in ((d.get("meta") or {}).get("cliMessage") or "")]
print(mine[0]["status"] if mine else "NOT_YET")' "$message"
}

while :; do
  still=""
  for service in $pending; do
    # A failed lookup is retried until the deadline, not taken as an answer.
    state="$(state_of "$service")" || state="UNKNOWN"
    echo "$service: $state"
    case "$state" in
      SUCCESS) ;;
      FAILED|CRASHED) echo "::error::$service deploy $state" >&2; exit 1 ;;
      *) still="$still $service" ;;
    esac
  done
  pending="$still"
  [ -n "$pending" ] || { echo "All services are live."; exit 0; }
  [ "$(date +%s)" -lt "$deadline" ] || { echo "::error::not live in time:$pending" >&2; exit 1; }
  sleep "${DEPLOY_POLL_SECONDS:-15}"
done
