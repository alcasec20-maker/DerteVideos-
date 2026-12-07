#!/usr/bin/env bash
# DerteVideos STAGING deploy — launched by /usr/local/sbin/dertevideos-deploy (root) as:
#   staging-deploy.sh <sha>
# Isolated stack (/opt/dertevideos-staging, project dertevideos-staging, own volume/DB/keys/.env.staging).
# Builds while the previous staging version keeps running; health check; automatic rollback on failure;
# real verification (python -m dertevideos.verify) printed without secrets. Never touches production.
set -Eeuo pipefail
NEW="${1:?sha}"
. /etc/dertevideos/staging.conf            # STAGING_DIR, PROD_NETWORK, STAGING_HOST
export PROD_NETWORK
STATE=/var/lib/dertevideos-deploy
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
log() { echo "[$(ts)] $*"; }
cd "$STAGING_DIR"
C=(docker compose -f deploy/docker-compose.staging.yml)
git fetch -q origin
git cat-file -e "$NEW^{commit}" || { log "✗ commit $NEW no encontrado"; exit 1; }
OLD="$(git rev-parse HEAD)"
OLDIMG=()
for s in api worker; do
  cid="$("${C[@]}" ps -q "$s" 2>/dev/null | head -1 || true)"
  [ -n "$cid" ] && docker tag "$(docker inspect -f '{{.Image}}' "$cid")" "dertevideos-staging-$s:dv-rollback" && OLDIMG+=("$s")
done
log "Staging ${OLD:0:9} → ${NEW:0:9}"
git reset -q --hard "$NEW"
echo "$NEW" > backend/dertevideos/BUILD_SHA; chmod 644 backend/dertevideos/BUILD_SHA
if ! nice -n 15 "${C[@]}" build; then
  git reset -q --hard "$OLD"; echo "$OLD" > backend/dertevideos/BUILD_SHA; chmod 644 backend/dertevideos/BUILD_SHA
  log "✗ La construcción falló: staging sigue en ${OLD:0:9}"; exit 1
fi
"${C[@]}" up -d
healthy() {
  for _ in $(seq 1 45); do
    "${C[@]}" exec -T api curl -fs -m 5 http://127.0.0.1:8000/healthz >/dev/null 2>&1 && return 0
    sleep 4
  done
  return 1
}
if ! healthy; then
  "${C[@]}" logs --tail=60 api | sed -E 's/((sk|rk|pk)[-_][A-Za-z0-9]{3})[A-Za-z0-9_-]{12,}/\1…/g' || true
  log "✗ Staging no supera la comprobación de salud: rollback a ${OLD:0:9}"
  git reset -q --hard "$OLD"; echo "$OLD" > backend/dertevideos/BUILD_SHA; chmod 644 backend/dertevideos/BUILD_SHA
  for s in "${OLDIMG[@]}"; do docker tag "dertevideos-staging-$s:dv-rollback" "dertevideos-staging-$s:latest"; done
  "${C[@]}" up -d --no-build
  exit 1
fi
echo "$NEW" >> "$STATE/staging-history"
log "✓ Staging ${NEW:0:9} en marcha: https://$STAGING_HOST"
log "Verificación real del entorno de pruebas:"
"${C[@]}" exec -T api python -m dertevideos.verify || log "⚠ Hay etapas que no pueden ejecutarse (ver «stages»)"
docker image prune -f >/dev/null 2>&1 || true
