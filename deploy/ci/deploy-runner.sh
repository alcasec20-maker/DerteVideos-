#!/usr/bin/env bash
# Installed by install.sh as /usr/local/sbin/dertevideos-deploy (root-owned, reached only via the SSH gate + sudo).
#   deploy <sha> [--force]           production deploy (drain, DB backup, health checks, automatic rollback, verify)
#   staging <sha>                    staging deploy (isolated stack, health check, automatic rollback, verify)
#   rollback production|staging      redeploy the previous successful version
#   status production|staging        deployed commit, containers, last deploy log
#   logs production|staging <svc> <lines>   container logs (secrets redacted)
#   verify production|staging        real provider/service verification (python -m dertevideos.verify)
#   diag production|staging          cross-container diagnostics (keys, DB, env presence) + disk/memory
# Deploys run detached (setsid) so a dropped connection never leaves them half-done; one at a time (flock).
set -Eeuo pipefail
CONF=/etc/dertevideos/deploy.conf
STATE=/var/lib/dertevideos-deploy
LOG_DIR=/var/log/dertevideos-deploy
. "$CONF"
BRANCH="${BRANCH:-main}"
mkdir -p "$STATE" "$LOG_DIR"
redact() { sed -E 's/((sk|rk|pk)[-_][A-Za-z0-9]{3})[A-Za-z0-9_-]{12,}/\1…/g; s/(Bearer |x-api-key: ?|xi-api-key: ?)[A-Za-z0-9._-]{8,}/\1…/Ig'; }

prod_compose() { local a=(); for f in $COMPOSE_FILES; do a+=(-f "$f"); done; (cd "$APP_DIR" && docker compose -p "$PROJECT" "${a[@]}" "$@"); }
stg_compose() { . /etc/dertevideos/staging.conf; export PROD_NETWORK; (cd "$STAGING_DIR" && docker compose -f deploy/docker-compose.staging.yml "$@"); }
target_ok() { [[ "$1" == "production" || "$1" == "staging" ]] || { echo "destino inválido (production|staging)"; exit 2; }; }
tc() { if [ "$1" = production ]; then shift; prod_compose "$@"; else shift; stg_compose "$@"; fi; }

run_detached() {   # $1 script path, rest args; streams log, returns script exit code
  local script="$1"; shift
  local LOG="$LOG_DIR/$(date -u +%Y%m%dT%H%M%S)-$(basename "$script" .sh).log" RC="$STATE/rc-$$"
  rm -f "$RC"
  setsid bash -c 'bash "$1" "${@:4}" 2>&1 </dev/null | sed -uE "s/((sk|rk|pk)[-_][A-Za-z0-9]{3})[A-Za-z0-9_-]{12,}/\1…/g" >"$2"; echo "${PIPESTATUS[0]}" >"$3"' _ "$script" "$LOG" "$RC" "$@" &
  local PID=$!
  echo "Log: $LOG"
  sleep 1
  tail -n +1 --pid="$PID" -F "$LOG" 2>/dev/null || true
  wait "$PID" 2>/dev/null || true
  for _ in $(seq 1 15); do [ -s "$RC" ] && break; sleep 1; done
  local code; code="$(cat "$RC" 2>/dev/null || echo 1)"; rm -f "$RC"
  ls -1t "$LOG_DIR"/*.log 2>/dev/null | tail -n +41 | xargs -r rm -f
  return "$code"
}

lock() { exec 9>/run/lock/dertevideos-deploy.lock; flock -n 9 || { echo "Hay otro despliegue en curso; esperando…"; flock -w 14400 9; }; }

fetch_verify() {   # $1 sha; must belong to main or staging on GitHub
  git -C "$APP_DIR" fetch -q origin
  git -C "$APP_DIR" merge-base --is-ancestor "$1" "origin/$BRANCH" 2>/dev/null \
    || git -C "$APP_DIR" merge-base --is-ancestor "$1" origin/staging 2>/dev/null \
    || { echo "El commit $1 no está en origin/$BRANCH ni en origin/staging; rechazado"; exit 4; }
}

cmd="${1:-}"; shift || true
case "$cmd" in
  deploy)
    SHA="${1:-}"; FORCE="${2:-}"
    [[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "SHA inválido"; exit 2; }
    lock; fetch_verify "$SHA"
    RUN="$STATE/run-prod-${SHA:0:12}.sh"; git -C "$APP_DIR" show "$SHA:deploy/ci/server-deploy.sh" > "$RUN"; chmod 700 "$RUN"
    code=0; run_detached "$RUN" "$SHA" $FORCE || code=$?; rm -f "$RUN"; exit $code ;;
  staging)
    SHA="${1:-}"
    [[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "SHA inválido"; exit 2; }
    [ -f /etc/dertevideos/staging.conf ] || { echo "Staging no instalado (ejecuta install.sh)"; exit 3; }
    lock; fetch_verify "$SHA"
    RUN="$STATE/run-stg-${SHA:0:12}.sh"; git -C "$APP_DIR" show "$SHA:deploy/ci/staging-deploy.sh" > "$RUN"; chmod 700 "$RUN"
    code=0; run_detached "$RUN" "$SHA" || code=$?; rm -f "$RUN"; exit $code ;;
  rollback)
    target_ok "${1:-}"
    H="$STATE/$([ "$1" = production ] && echo history || echo staging-history)"
    PREV="$(tac "$H" 2>/dev/null | awk '!seen[$0]++' | sed -n 2p)"
    [ -n "$PREV" ] || { echo "No hay una versión anterior registrada para $1"; exit 3; }
    echo "Rollback de $1 a ${PREV:0:9}"
    if [ "$1" = production ]; then exec "$0" deploy "$PREV" --force; else exec "$0" staging "$PREV"; fi ;;
  status)
    target_ok "${1:-}"
    if [ "$1" = production ]; then echo "Commit: $(cat "$STATE/deployed" 2>/dev/null || git -C "$APP_DIR" rev-parse HEAD)"
    else . /etc/dertevideos/staging.conf; echo "Commit: $(cat "$STAGING_DIR/backend/dertevideos/BUILD_SHA" 2>/dev/null)"; echo "URL: https://$STAGING_HOST"; fi
    tc "$1" ps 2>&1 | redact
    pat="$([ "$1" = production ] && echo 'run-prod' || echo 'run-stg')"
    last="$(ls -1t "$LOG_DIR"/*.log 2>/dev/null | grep "$pat" | head -1 || true)"
    [ -n "$last" ] && { echo; echo "Último despliegue: $last"; tail -n 30 "$last"; }; exit 0 ;;
  logs)
    target_ok "${1:-}"; SVC="${2:-api}"; N="${3:-200}"
    [[ "$SVC" =~ ^(api|worker|caddy|worker-gpu)$ ]] || { echo "servicio inválido"; exit 2; }
    [[ "$N" =~ ^[0-9]{1,4}$ ]] || N=200
    [ "$1" = staging ] && [ "$SVC" = caddy ] && { echo "Caddy es compartido: usa production"; exit 2; }
    tc "$1" logs --no-color --tail "$N" "$SVC" 2>&1 | redact ;;
  verify)
    target_ok "${1:-}"
    tc "$1" exec -T api python -m dertevideos.verify 2>&1 | redact || true
    for w in $(tc "$1" ps --services 2>/dev/null | grep -E '^worker' || true); do
      echo "--- $w (lo que ve este contenedor)"; tc "$1" exec -T "$w" python -m dertevideos.verify --process-only 2>&1 | redact || true
    done ;;
  diag)
    target_ok "${1:-}"
    tc "$1" exec -T api python -c "import json; from dertevideos.services import build_context; from dertevideos import diagnostics as d; print(json.dumps(d.overview(build_context()), indent=1, default=str))" 2>&1 | redact || true
    echo; df -h / | tail -1; free -m | sed -n 2p; docker system df 2>/dev/null | head -5 ;;
  *) echo "uso: deploy <sha> [--force] | staging <sha> | rollback|status|verify|diag production|staging | logs production|staging <svc> <n>"; exit 2 ;;
esac
