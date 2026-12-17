#!/usr/bin/env bash
# Delete everything for a phone number in production, exactly like the user
# pressing "Delete account": Gmail watch stopped, Google access revoked,
# WhatsApp history, knowledge graph, nudges and every other row deleted.
# Prints what was deleted and whether anything is left.
#
#   scripts/delete_account.sh 918000000001      (with the country code: the endpoint needs the full number)
#
# Needs the Railway CLI, logged in and linked to wi-platform. The call runs
# inside the wi-web-service container, which already holds
# INTERNAL_SERVICE_TOKEN: the token is never read out of Railway, printed or
# sent from this machine (production secrets are sealed, docs/security/SECRETS.md).
set -euo pipefail
PHONE="${1:?usage: scripts/delete_account.sh <phone number>}"
PHONE="${PHONE//[^0-9]/}"
[ -n "$PHONE" ] || { echo "Not a phone number"; exit 1; }

railway ssh --service wi-web-service --environment production -- python -c "
import os, sys, urllib.error, urllib.request
request = urllib.request.Request(
    'http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/internal/ops/accounts/by-phone/$PHONE',
    method='DELETE', headers={'X-Service-Token': os.environ['INTERNAL_SERVICE_TOKEN']},
)
try:
    with urllib.request.urlopen(request, timeout=120) as response:
        print(response.read().decode())
except urllib.error.HTTPError as error:
    print(error.code, error.read().decode())
    sys.exit(1)
" | python3 -m json.tool
