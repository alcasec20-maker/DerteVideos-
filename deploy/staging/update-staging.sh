#!/usr/bin/env bash
# Installed as /usr/local/sbin/dertevideos-staging-update (systemd timer, every 2 min).
# Pulls the `staging` branch; if it changed, rebuilds and restarts ONLY the staging containers.
# Never touches production containers, volumes or .env. Keeps the previous images if the build fails.
set -Eeuo pipefail
DIR=/opt/dertevideos-staging
LOG=/var/log/dertevideos-staging.log
. /etc/dertevideos/staging.conf
export PROD_NETWORK
exec 9>/run/lock/dertevideos-staging.lock
flock -n 9 || exit 0
cd "$DIR"
git fetch -q origin staging
NEW="$(git rev-parse origin/staging)"
[ "$NEW" = "$(cat backend/dertevideos/BUILD_SHA 2>/dev/null)" ] && [ "${1:-}" != "--force" ] && exit 0
{
  echo "[$(date -u +%FT%TZ)] staging → ${NEW:0:9}"
  OLD="$(git rev-parse HEAD)"
  git reset -q --hard "$NEW"
  echo "$NEW" > backend/dertevideos/BUILD_SHA
  if ! nice -n 15 docker compose -f deploy/docker-compose.staging.yml build; then
    echo "✗ build falló: se mantiene ${OLD:0:9}"; git reset -q --hard "$OLD"; echo "$OLD" > backend/dertevideos/BUILD_SHA; exit 1
  fi
  docker compose -f deploy/docker-compose.staging.yml up -d
  for i in $(seq 1 40); do
    docker compose -f deploy/docker-compose.staging.yml exec -T api curl -fs -m 5 http://127.0.0.1:8000/healthz >/dev/null 2>&1 && { echo "✓ staging ${NEW:0:9} en marcha"; break; }
    sleep 3
  done
  docker image prune -f >/dev/null 2>&1 || true
} >>"$LOG" 2>&1
