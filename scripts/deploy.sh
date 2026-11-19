#!/usr/bin/env bash
# Deploy to Railway production from main - and only from main.
#
#   scripts/deploy.sh                         all services
#   scripts/deploy.sh wi-web-service ...      just these
#
# Refuses unless the checkout is on main, has no uncommitted changes and is
# exactly origin/main. (On 2026-11-10 an out-of-date checkout was deployed
# over production and broke nudges.) Services also refuse to start if their
# code is older than the database - see wi_common/db/schema_guard.py.
set -euo pipefail
ALL=(wi-super-root wi-web-service wi-ingestion wi-nudges-worker llm-gateway)
SERVICES=("$@"); [ ${#SERVICES[@]} -eq 0 ] && SERVICES=("${ALL[@]}")

cd "$(git rev-parse --show-toplevel)"
branch="$(git rev-parse --abbrev-ref HEAD)"
[ "$branch" = "main" ] || { echo "Refusing: on branch '$branch', not main."; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "Refusing: uncommitted changes. Commit or stash them first."; exit 1; }
git fetch --quiet origin main
local_sha="$(git rev-parse HEAD)"; remote_sha="$(git rev-parse origin/main)"
[ "$local_sha" = "$remote_sha" ] || { echo "Refusing: local main ($local_sha) is not origin/main ($remote_sha). Run: git pull"; exit 1; }

short="${local_sha:0:7}"
# Each service's /health reports this commit (llm_gateway/build_info.py);
# removed again after the upload so the checkout stays clean.
echo "$local_sha" > llm_gateway/BUILD_COMMIT
trap 'rm -f llm_gateway/BUILD_COMMIT' EXIT
for service in "${SERVICES[@]}"; do
  case " ${ALL[*]} " in *" $service "*) ;; *) echo "Unknown service: $service"; exit 1;; esac
  echo "Deploying $service from main $short"
  railway up --service "$service" --environment production --detach -m "main $short" >/dev/null
done
# Mark what is now deployed - CI's auto-deploy compares against this tag to
# spot migrations that still need applying by hand.
git tag -f production "$local_sha" >/dev/null
git push --quiet -f origin refs/tags/production
echo "Queued. Check it went live with: SMOKE_EXPECTED_COMMIT=$local_sha python -m pytest smoke -q"
echo "Queued. Follow progress in Railway; a build older than the database will refuse to start."
