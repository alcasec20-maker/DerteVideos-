#!/usr/bin/env bash
# Installed by setup-server.sh as /usr/local/sbin/dertevideos-deploy (root-owned, run via sudo).
#   dertevideos-deploy deploy <sha> [--force]   fetch, verify the commit is on origin/main, deploy it
#   dertevideos-deploy status                    current commit and last deploy log
# The deploy runs detached (setsid) so a dropped SSH/GitHub connection never leaves it half-done;
# this process only streams its log and returns its exit code. A lock prevents concurrent deploys.
set -Eeuo pipefail
CONF=/etc/dertevideos/deploy.conf
STATE=/var/lib/dertevideos-deploy
LOG_DIR=/var/log/dertevideos-deploy
. "$CONF"
BRANCH="${BRANCH:-main}"
mkdir -p "$STATE" "$LOG_DIR"
cd "$APP_DIR"

case "${1:-}" in
  status)
    echo "Commit desplegado: $(cat "$STATE/deployed" 2>/dev/null || git rev-parse HEAD)"
    last="$(ls -1t "$LOG_DIR"/*.log 2>/dev/null | head -1 || true)"
    [ -n "$last" ] && { echo "Último log: $last"; tail -n 25 "$last"; }
    exit 0 ;;
  deploy) ;;
  *) echo "uso: dertevideos-deploy deploy <sha> [--force] | status"; exit 2 ;;
esac

SHA="${2:-}"; FORCE="${3:-}"
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "SHA inválido"; exit 2; }
[[ -z "$FORCE" || "$FORCE" == "--force" ]] || { echo "opción inválida"; exit 2; }

exec 9>/run/lock/dertevideos-deploy.lock
if ! flock -n 9; then
  echo "Hay otro despliegue en curso; esperando a que termine…"
  flock -w 14400 9 || { echo "Tiempo de espera agotado"; exit 3; }
fi

git fetch --quiet origin "$BRANCH"
git merge-base --is-ancestor "$SHA" "origin/$BRANCH" || { echo "El commit $SHA no está en origin/$BRANCH; rechazado"; exit 4; }

# Run the deploy script exactly as it exists in the commit being deployed.
RUN="$STATE/run-${SHA:0:12}.sh"
git show "$SHA:deploy/ci/server-deploy.sh" > "$RUN"
chmod 700 "$RUN"
LOG="$LOG_DIR/$(date -u +%Y%m%dT%H%M%S)-${SHA:0:9}.log"
RC="$STATE/rc-$$"
rm -f "$RC"
# fd 9 (the lock) is inherited by the detached child: the lock is held until the deploy really ends.
setsid bash -c '"$1" "$2" "$3" >"$4" 2>&1 </dev/null; echo $? >"$5"' _ "$RUN" "$SHA" "$FORCE" "$LOG" "$RC" &
PID=$!
echo "Log del despliegue: $LOG"
tail -n +1 --pid="$PID" -F "$LOG" 2>/dev/null || true
wait "$PID" 2>/dev/null || true
for _ in $(seq 1 10); do [ -s "$RC" ] && break; sleep 1; done
code="$(cat "$RC" 2>/dev/null || echo 1)"; rm -f "$RC" "$RUN"
ls -1t "$LOG_DIR"/*.log | tail -n +31 | xargs -r rm -f   # keep the last 30 logs
exit "$code"
