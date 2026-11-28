#!/usr/bin/env bash
# Start the isolated load testing stack, seed synthetic data, run k6 profiles and record resource use.
#
#   bash scripts/load/run_load_test.sh smoke load stress spike soak
#   BACKEND_CPUS=2.0 WEB_CONCURRENCY=2 bash scripts/load/run_load_test.sh load
#
# Needs Docker, k6 and Python with the backend requirements (PYTHON overrides "python").
# Results go to load-results/ (ignored by git). KEEP=1 leaves the stack running afterwards.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
results="${RESULTS_DIR:-load-results}"
python_bin="${PYTHON:-python}"
profiles=("${@:-smoke}")
compose() { docker compose -f "$here/docker-compose.load.yml" "$@"; }

# Throwaway secrets, new for every run.
export JWT_SECRET="$("$python_bin" -c 'import secrets; print(secrets.token_urlsafe(48))')"
export MFA_ENCRYPTION_KEY="$("$python_bin" -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
export LOAD_PORT="${LOAD_PORT:-18000}"
export BASE_URL="http://127.0.0.1:$LOAD_PORT"
export STAFF_EMAIL="load.dispatcher@example.in"
export STAFF_PASSWORD="Load-$("$python_bin" -c 'import secrets; print(secrets.token_urlsafe(18))')-9a"

cleanup() { [ "${KEEP:-0}" = "1" ] || compose down --volumes --remove-orphans; }
trap cleanup EXIT

mkdir -p "$results"
compose up --build --detach
for _ in $(seq 1 90); do
  curl -fsS --max-time 3 "$BASE_URL/api/v1/health" > /dev/null 2>&1 && break
  sleep 2
done
curl -fsS --max-time 3 "$BASE_URL/api/v1/health" > /dev/null

output="$(compose exec -T -e DRCH_STAFF_PASSWORD="$STAFF_PASSWORD" backend \
  python -m app.cli create-staff --email "$STAFF_EMAIL" --name "Load Dispatcher" --permissions DISPATCH,CLOSURE)"
export STAFF_TOTP_SECRET="$(printf '%s\n' "$output" | tr -d '\r' | awk '/Secret key/ {sub(/.*Secret key *: */, ""); gsub(/ /, ""); print}')"
compose exec -T db psql -q -U postgres -d drch_load_test < "$here/seed_load_data.sql"

status=0
for profile in "${profiles[@]}"; do
  echo "=== k6 profile: $profile ==="
  # Sample container CPU and memory while the test runs.
  stats="$results/$profile-resources.csv"
  echo "name,cpu,memory" > "$stats"
  ( while true; do
      docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}' \
        resq-load-backend-1 resq-load-db-1 >> "$stats" 2> /dev/null || true
      sleep 3
    done ) &
  sampler=$!
  PROFILE="$profile" SUMMARY="$results/$profile.json" k6 run --quiet "$here/resq_load.js" || status=$?
  kill "$sampler" 2> /dev/null || true
  wait "$sampler" 2> /dev/null || true
  compose logs --no-color --since 20m backend > "$results/$profile-backend.log" 2>&1 || true
done
exit "$status"
