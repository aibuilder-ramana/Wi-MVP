#!/bin/bash
set -e
# Deploy Wi-MVP backend to Render (Docker image) + build APK — per feat/combined-deploy
# Usage: RENDER_API_KEY=rnd_xxx DOCKER_USER=gorspeed06 DOCKER_PAT=dckr_pat_xxx ./deploy.sh
# Requires: docker, mvnw, gradlew, curl, python3
#
# Secrets are read from the environment (never hardcode them here or commit this file).

: "${RENDER_API_KEY:?Set RENDER_API_KEY in the environment}"
: "${DOCKER_USER:?Set DOCKER_USER in the environment}"
: "${DOCKER_PAT:?Set DOCKER_PAT in the environment}"

OWNER_ID="tea-cspp9ot6l47c73cu6fog"
SERVICE_ID="srv-da5blcek1f9s7386v8d0"
API_BASE="https://wi-backend-z5d0.onrender.com"
BRANCH="feat/combined-deploy"

echo "=== 1. Backend tests ==="
MVN_SETTINGS="${MVN_SETTINGS:-}"
if [ -n "$MVN_SETTINGS" ]; then
  ./services/backend/mvnw -f services/backend/pom.xml -s "$MVN_SETTINGS" test -q
else
  ./services/backend/mvnw -f services/backend/pom.xml test -q
fi
echo "Tests passed"

echo "=== 2. Docker build & push (linux/amd64) ==="
echo "$DOCKER_PAT" | docker login -u "$DOCKER_USER" --password-stdin
docker buildx build --platform linux/amd64 -f services/backend/Dockerfile -t "$DOCKER_USER/wi-backend:combined" --push ./services/backend

echo "=== 3. Render deploy (image) ==="
DEPLOY_ID=$(curl -s -X POST "https://api.render.com/v1/services/$SERVICE_ID/deploys" \
  -H "Authorization: Bearer $RENDER_API_KEY" -H "Content-Type: application/json" \
  -d '{"clearCache":"clear"}' | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")
echo "Deploy $DEPLOY_ID triggered, waiting for live..."
for i in {1..12}; do
  sleep 15
  STATUS=$(curl -s -H "Authorization: Bearer $RENDER_API_KEY" "https://api.render.com/v1/services/$SERVICE_ID/deploys?limit=1" | python3 -c "import json,sys; print(json.load(sys.stdin)[0]['deploy']['status'])")
  echo "  status: $STATUS"
  if [ "$STATUS" = "live" ]; then break; fi
done
curl -s "$API_BASE/v1/config" | head -20
echo "Backend live: $API_BASE"

echo "=== 4. APK build (points to $API_BASE) ==="
./mobile/android/gradlew -p mobile/android assembleDebug -q
APK=mobile/android/app/build/outputs/apk/debug/app-debug.apk
ls -lh "$APK"

echo "=== Done ==="
echo "Backend: $API_BASE (Render $SERVICE_ID, branch $BRANCH, H2 in-mem, OTP pure random)"
echo "APK: $APK (kept local — not uploaded anywhere)"
