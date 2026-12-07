#!/usr/bin/env bash
# DerteVideos — zero-surprise deploy on the production VM. Runs as root, launched by
# /usr/local/sbin/dertevideos-deploy (see deploy/ci/deploy-runner.sh). Never call it by hand
# unless you know why; use:  sudo dertevideos-deploy deploy <commit-sha>
#
# Guarantees:
#  * .env, API keys, encryption keys, Docker volumes (database, videos, Caddy certificates)
#    are never written, recreated or deleted. The script verifies .env is byte-identical at the end.
#  * Server-only fixes to Dockerfile / compose / requirements (captured once by setup-server.sh
#    in /etc/dertevideos/local.patch) are re-applied on top of every new commit (3-way merge).
#    If they no longer apply cleanly, the deploy aborts and nothing is restarted.
#  * Images are built while the old version keeps serving. Workers are then drained gracefully:
#    each finishes the job it is running (render, narration, assembly…) and stops; queued jobs
#    stay in the database and resume on the new version. Productions resume from their last
#    completed task — no work is lost.
#  * Only the app services (api + workers) are recreated. Caddy (domain + HTTPS certificates)
#    is never recreated; it is only reloaded if the Caddyfile changed.
#  * SQLite is snapshotted (online backup API) before the swap.
#  * Health checks after the swap; on failure the previous images and commit are restored.
set -Eeuo pipefail
umask 027

NEW="${1:?usage: server-deploy.sh <commit-sha> [--force]}"
FORCE="${2:-}"
CONF=/etc/dertevideos/deploy.conf
STATE=/var/lib/dertevideos-deploy
[ -r "$CONF" ] || { echo "✗ Falta $CONF (ejecuta deploy/ci/setup-server.sh una vez)"; exit 2; }
# shellcheck disable=SC1090
. "$CONF"
: "${APP_DIR:?}" "${COMPOSE_FILES:?}" "${PROJECT:?}"
DRAIN_TIMEOUT="${DRAIN_TIMEOUT:-7200}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-240}"
KEEP_BACKUPS="${KEEP_BACKUPS:-10}"
LOCAL_PATCH="${LOCAL_PATCH:-/etc/dertevideos/local.patch}"
MIN_FREE_GB="${MIN_FREE_GB:-6}"
export DOMAIN="${DOMAIN:-}"
mkdir -p "$STATE"

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
log() { echo "[$(ts)] $*"; }
step() { echo; echo "[$(ts)] ▶ $*"; }
die() { trap - ERR; echo "[$(ts)] ✗ $*" >&2; exit 1; }

cd "$APP_DIR"
CF=(); for f in $COMPOSE_FILES; do CF+=(-f "$f"); done
compose() { docker compose -p "$PROJECT" "${CF[@]}" "$@"; }

# ---------------------------------------------------------------- preflight
step "Comprobaciones previas"
[ -f .env ] || die ".env no existe en $APP_DIR — no se despliega"
ENV_SUM_BEFORE="$(sha256sum .env | cut -d' ' -f1)"
docker info >/dev/null 2>&1 || die "Docker no responde"
compose config -q || die "docker compose config inválido"
DOCKER_ROOT="$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || echo /)"; [ -d "$DOCKER_ROOT" ] || DOCKER_ROOT=/
FREE_GB="$(df -BG --output=avail "$DOCKER_ROOT" 2>/dev/null | tail -1 | tr -dc 0-9 || true)"; FREE_GB=${FREE_GB:-99}
[ "$FREE_GB" -ge "$MIN_FREE_GB" ] || die "Solo quedan ${FREE_GB} GB libres (mínimo ${MIN_FREE_GB}). Libera espacio: docker image prune"
OLD="$(git rev-parse HEAD)"
git cat-file -e "$NEW^{commit}" || die "Commit $NEW no encontrado"
log "Actual: ${OLD:0:9}  →  Nuevo: ${NEW:0:9}"
FULL_FIRST=0; [ -f "$STATE/first-deploy-pending" ] && FULL_FIRST=1
if [ "$OLD" = "$NEW" ] && [ "$FORCE" != "--force" ] && [ $FULL_FIRST = 0 ]; then
  log "Ya desplegado. Nada que hacer."; exit 0
fi

# services built from this repo's Dockerfile(s) that are enabled (profiles respected)
mapfile -t APP_SERVICES < <(compose config --format json | python3 -c '
import json,sys; c=json.load(sys.stdin)
for n,s in c.get("services",{}).items():
    if "build" in s: print(n)')
[ ${#APP_SERVICES[@]} -gt 0 ] || die "No hay servicios con build en el compose"
WORKERS=(); for s in "${APP_SERVICES[@]}"; do [ "$s" != "api" ] && WORKERS+=("$s"); done
log "Servicios de la aplicación: ${APP_SERVICES[*]} (Caddy y volúmenes no se tocan)"

image_name() {   # image name compose uses for a built service
  compose config --format json | python3 -c '
import json,sys; c=json.load(sys.stdin); s=sys.argv[1]
print(c["services"][s].get("image") or (c.get("name") or sys.argv[2]) + "-" + s)' "$1" "$PROJECT"
}

# ---------------------------------------------------------------- checkout + local fixes
apply_local_patch() {
  [ -s "$LOCAL_PATCH" ] || return 0
  git apply --3way --whitespace=nowarn "$LOCAL_PATCH"
}
restore_checkout() {
  log "Restaurando código ${OLD:0:9}"
  git checkout -f -q "$OLD"
  apply_local_patch || log "⚠ el parche local no se pudo reaplicar sobre ${OLD:0:9}; revisa $LOCAL_PATCH"
}

PHASE=pre
on_err() {
  local rc=$?; trap - ERR
  case "$PHASE" in
    checked_out) log "Error inesperado (código $rc) antes de reiniciar nada"; restore_checkout ;;
    swapped) log "Error inesperado (código $rc) tras el arranque"; rollback || true ;;
  esac
  exit "$rc"
}
trap on_err ERR

step "Actualizando código"
BK="$STATE/tracked-changes-$(date -u +%Y%m%dT%H%M%S).patch"
git diff HEAD > "$BK" || true
[ -s "$BK" ] && log "Cambios locales actuales guardados en $BK" || rm -f "$BK"
git checkout -f -q "$NEW"
PHASE=checked_out
if ! apply_local_patch; then
  restore_checkout
  die "Las correcciones locales del servidor ($LOCAL_PATCH) chocan con el commit nuevo. No se ha reiniciado nada. Revisa el parche."
fi
[ -s "$LOCAL_PATCH" ] && log "Correcciones locales del servidor reaplicadas ($(grep -c '^diff --git' "$LOCAL_PATCH") archivo(s))"

CHANGED="$(git diff --name-only "$OLD" "$NEW" || true)"
NEED_BUILD=0; CADDY_CHANGED=0
# any new commit is rebuilt (layer cache keeps it fast) so the image always carries its BUILD_SHA for /healthz
if [ $FULL_FIRST = 1 ] || [ "$FORCE" = "--force" ] || [ "$OLD" != "$NEW" ]; then NEED_BUILD=1; fi
grep -Eq '^(backend/|Dockerfile|docker-compose|deploy/Dockerfile|deploy/docker-compose)' <<<"$CHANGED" && NEED_BUILD=1
grep -Eq '(^|/)Caddyfile$' <<<"$CHANGED" && CADDY_CHANGED=1
log "Archivos cambiados: $(wc -l <<<"$CHANGED" | tr -d ' ') · reconstruir: $([ $NEED_BUILD = 1 ] && echo sí || echo no) · Caddyfile: $([ $CADDY_CHANGED = 1 ] && echo cambia || echo igual)"

if [ $NEED_BUILD = 0 ]; then
  [ $CADDY_CHANGED = 1 ] && { compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile && log "Caddy recargado"; }
  git rev-parse HEAD > "$STATE/deployed"
  log "✓ Sin cambios de aplicación: código actualizado, contenedores intactos"; exit 0
fi

# ---------------------------------------------------------------- build (old version keeps serving)
step "Etiquetando imágenes actuales para rollback"
declare -A IMG
for s in "${APP_SERVICES[@]}"; do
  IMG[$s]="$(image_name "$s")"
  cid="$(compose ps -q "$s" 2>/dev/null | head -1 || true)"
  if [ -n "$cid" ]; then
    docker tag "$(docker inspect -f '{{.Image}}' "$cid")" "${IMG[$s]}:dv-rollback" && log "$s → ${IMG[$s]}:dv-rollback"
  fi
done

echo "$NEW" > backend/dertevideos/BUILD_SHA; chmod 644 backend/dertevideos/BUILD_SHA        # /healthz reports the deployed commit
step "Construyendo imágenes (la versión actual sigue atendiendo)"
if ! nice -n 10 docker compose -p "$PROJECT" "${CF[@]}" build --pull "${APP_SERVICES[@]}"; then
  restore_checkout
  die "Falló la construcción. La versión anterior sigue en marcha sin cambios."
fi

# ---------------------------------------------------------------- DB snapshot
step "Copia de seguridad de la base de datos"
compose exec -T api python - "$OLD" "$KEEP_BACKUPS" <<'PY' || die "No se pudo hacer la copia de la base de datos; despliegue cancelado sin cambios"
import os, sqlite3, sys, time, glob
from pathlib import Path
d = Path(os.environ.get("DV_DATA_DIR", "/data"))
db = Path(os.environ.get("DV_DATABASE_PATH", str(d / "dertevideos.sqlite3")))
out = d / "backups"; out.mkdir(parents=True, exist_ok=True)
dst = out / f"pre-deploy-{time.strftime('%Y%m%dT%H%M%S')}-{sys.argv[1][:9]}.sqlite3"
src = sqlite3.connect(f"file:{db}?mode=ro", uri=True); bk = sqlite3.connect(dst)
src.backup(bk); bk.close(); src.close()
for old in sorted(glob.glob(str(out / "pre-deploy-*.sqlite3")))[:-int(sys.argv[2])]:
    os.remove(old)
print(f"copia: {dst} ({dst.stat().st_size // 1024} KB)")
PY

# ---------------------------------------------------------------- drain workers
active_jobs() {
  compose exec -T api python - <<'PY' 2>/dev/null || echo "?"
import os, sqlite3
from pathlib import Path
d = Path(os.environ.get("DV_DATA_DIR", "/data"))
db = Path(os.environ.get("DV_DATABASE_PATH", str(d / "dertevideos.sqlite3")))
c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
print(c.execute("SELECT COUNT(*) FROM jobs WHERE status='running'").fetchone()[0])
PY
}
step "Drenando workers (cada uno termina su trabajo actual; la cola queda en la base de datos)"
log "Trabajos en ejecución ahora: $(active_jobs)"
if [ ${#WORKERS[@]} -gt 0 ]; then
  log "Esperando hasta ${DRAIN_TIMEOUT}s a que terminen…"
  compose stop -t "$DRAIN_TIMEOUT" "${WORKERS[@]}"
  log "Workers detenidos limpiamente"
fi

# ---------------------------------------------------------------- swap + health
healthy() {
  local deadline=$((SECONDS + HEALTH_TIMEOUT)) cid st
  while [ $SECONDS -lt $deadline ]; do
    cid="$(compose ps -q api | head -1)"
    st="$( [ -n "$cid" ] && docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$cid" || echo missing)"
    if [ "$st" = "healthy" ] || { [ "$st" = "running" ] && compose exec -T api curl -fs --max-time 5 http://127.0.0.1:8000/healthz >/dev/null 2>&1; }; then
      break
    fi
    sleep 4
  done
  [ $SECONDS -lt $deadline ] || { log "API no saludable (estado: $st)"; return 1; }
  if [ -n "$DOMAIN" ] && [ "$DOMAIN" != "localhost" ]; then
    local ok=0
    for _ in $(seq 1 15); do curl -fsS --max-time 10 "https://$DOMAIN/healthz" >/dev/null 2>&1 && { ok=1; break; }; sleep 4; done
    [ $ok = 1 ] || { log "https://$DOMAIN/healthz no responde"; return 1; }
    log "https://$DOMAIN/healthz ✓"
  fi
  sleep 15   # workers must stay up (not crash-looping)
  local s bad=0
  for s in "${WORKERS[@]}"; do
    while read -r c; do
      [ -z "$c" ] && continue
      [ "$(docker inspect -f '{{.State.Status}}:{{.State.Restarting}}' "$c")" = "running:false" ] || { log "$s ($c) no está estable"; bad=1; }
    done < <(compose ps -q "$s")
  done
  [ $bad = 0 ]
}

rollback() {
  step "ROLLBACK a ${OLD:0:9}"
  restore_checkout
  local s have=1
  for s in "${APP_SERVICES[@]}"; do
    if docker image inspect "${IMG[$s]}:dv-rollback" >/dev/null 2>&1; then docker tag "${IMG[$s]}:dv-rollback" "${IMG[$s]}:latest"; else have=0; fi
  done
  if [ $have = 1 ]; then compose up -d --no-deps --no-build "${APP_SERVICES[@]}"
  else compose up -d --no-deps --build "${APP_SERVICES[@]}"; fi
  if healthy; then log "Rollback completado: la versión anterior vuelve a estar en marcha"
  else log "⚠ La versión anterior tampoco supera la comprobación. Revisa: docker compose logs api"; fi
}

PHASE=swapped
step "Arrancando la versión nueva (${APP_SERVICES[*]})"
if ! compose up -d --no-deps --no-build "${APP_SERVICES[@]}"; then rollback; die "Fallo al arrancar la versión nueva"; fi
step "Comprobaciones de salud"
if ! healthy; then
  compose logs --tail=60 api || true
  rollback; die "La versión nueva no superó las comprobaciones de salud; se restauró la anterior"
fi

[ $CADDY_CHANGED = 1 ] && { compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile && log "Caddy recargado (sin reiniciar, certificados intactos)"; }

# ---------------------------------------------------------------- real verification in production (no secrets printed)
step "Verificación real en producción"
compose exec -T api python -m dertevideos.verify || log "⚠ Verificación: hay etapas que no pueden ejecutarse (ver «stages» arriba)"
for w in "${WORKERS[@]}"; do
  log "Worker $w (lo que ve este contenedor):"
  compose exec -T "$w" python -m dertevideos.verify --process-only || true
done

# ---------------------------------------------------------------- post-checks
[ "$(sha256sum .env | cut -d' ' -f1)" = "$ENV_SUM_BEFORE" ] || log "⚠ .env ha cambiado durante el despliegue (no debería ocurrir)"
docker image prune -f >/dev/null 2>&1 || true   # only dangling layers; :dv-rollback tags are kept
PHASE=done
git rev-parse HEAD > "$STATE/deployed"
echo "$NEW" >> "$STATE/history"
rm -f "$STATE/first-deploy-pending"
log "Trabajos en ejecución tras el arranque: $(active_jobs)"
echo
log "✓ Desplegado ${NEW:0:9} en ${DOMAIN:-local}"
