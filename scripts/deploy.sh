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
#
# The 'production' tag moves only after every service was deployed, Railway
# reports each one live and the smoke tests pass.
set -euo pipefail
ALL=(wi-super-root wi-web-service wi-ingestion wi-nudges-worker llm-gateway wi-expert wi-criticality)
SERVICES=("$@"); [ ${#SERVICES[@]} -eq 0 ] && SERVICES=("${ALL[@]}")

cd "$(git rev-parse --show-toplevel)"
branch="$(git rev-parse --abbrev-ref HEAD)"
[ "$branch" = "main" ] || { echo "Refusing: on branch '$branch', not main."; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "Refusing: uncommitted changes. Commit or stash them first."; exit 1; }
git fetch --quiet origin main
local_sha="$(git rev-parse HEAD)"; remote_sha="$(git rev-parse origin/main)"
[ "$local_sha" = "$remote_sha" ] || { echo "Refusing: local main ($local_sha) is not origin/main ($remote_sha). Run: git pull"; exit 1; }

for service in "${SERVICES[@]}"; do
  case " ${ALL[*]} " in *" $service "*) ;; *) echo "Unknown service: $service"; exit 1;; esac
done

short="${local_sha:0:7}"
# Names these deployments in Railway, so the wait below finds this run's.
message="main $short (manual $(date +%s))"
# Each service's /health reports this commit (llm_gateway/build_info.py);
# removed again on exit so the checkout stays clean.
echo "$local_sha" > llm_gateway/BUILD_COMMIT
trap 'rm -f llm_gateway/BUILD_COMMIT' EXIT
for service in "${SERVICES[@]}"; do
  echo "Deploying $service from main $short"
  railway up --service "$service" --environment production --detach -m "$message" >/dev/null
done

echo "Queued. Waiting for Railway (a build older than the database refuses to start)."
scripts/wait_for_deploy.sh "$message" "${SERVICES[@]}" \
  || { echo "Not marked as deployed: see the failure above." >&2; exit 1; }

for service in "${ALL[@]}"; do
  case " ${SERVICES[*]} " in
    *" $service "*) ;;
    *) echo "Live. The 'production' tag is not moved: only a deploy of every service marks the commit deployed."; exit 0 ;;
  esac
done
if python3 -c "import pytest, httpx" 2>/dev/null; then
  SMOKE_EXPECTED_COMMIT="$local_sha" python3 -m pytest smoke -q -p no:warnings \
    || { echo "Not marked as deployed: the smoke tests failed." >&2; exit 1; }
else
  echo "Smoke tests NOT run (python3 has no pytest and httpx). Run them by hand:"
  echo "  SMOKE_EXPECTED_COMMIT=$local_sha python -m pytest smoke -q"
fi

# Mark what is now deployed - CI's auto-deploy compares against this tag to
# spot migrations that still need applying by hand.
git tag -f production "$local_sha" >/dev/null
git push --quiet -f origin refs/tags/production
echo "Deployed main $short and moved the 'production' tag."
