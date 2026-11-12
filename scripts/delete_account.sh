#!/usr/bin/env bash
# Delete everything for a phone number in production, exactly like the user
# pressing "Delete account": Gmail watch stopped, Google access revoked,
# WhatsApp history, knowledge graph, nudges and every other row deleted.
# Prints what was deleted and whether anything is left.
#
#   scripts/delete_account.sh 8307952536        (country code optional)
#
# Needs the Railway CLI, logged in and linked to wi-platform. The service
# token is read from Railway and never printed.
set -euo pipefail
PHONE="${1:?usage: scripts/delete_account.sh <phone number>}"
PHONE="${PHONE//[^0-9]/}"
BASE_URL="${WI_WEB_URL:-https://beta.getwi.app}"

TOKEN="$(railway variable list --service wi-web-service --environment production --kv \
  | sed -n 's/^INTERNAL_SERVICE_TOKEN=//p')"
[ -n "$TOKEN" ] || { echo "Could not read INTERNAL_SERVICE_TOKEN from Railway (run: railway login && railway link)"; exit 1; }

curl -sS --fail-with-body -X DELETE -H "X-Service-Token: $TOKEN" \
  "$BASE_URL/internal/ops/accounts/by-phone/$PHONE" | python3 -m json.tool
