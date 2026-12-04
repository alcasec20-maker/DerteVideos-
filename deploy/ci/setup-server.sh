#!/usr/bin/env bash
# One-time CI/CD setup on the DerteVideos server (Ubuntu 24.04). Run as root:
#   curl -fsSL https://raw.githubusercontent.com/alcasec20-maker/dertevideos-/main/deploy/ci/setup-server.sh -o /root/dv-setup.sh
#   bash /root/dv-setup.sh
# Options: --app-dir DIR  --domain videos.derteapp.com  --host 159.89.136.165  --rotate-key
#
# What it does — and what it never does:
#  ✓ creates the user "dvdeploy" (no password, no docker group) whose SSH key can ONLY run the
#    deploy command (forced command + one single-purpose sudo rule)
#  ✓ links the existing app folder to the GitHub repo WITHOUT changing any file in it
#  ✓ saves your server-only fixes (Dockerfile, compose, requirements…) to /etc/dertevideos/local.patch
#    so every future deploy re-applies them
#  ✓ backs up the app folder (code + .env) to /var/backups/dertevideos (root only)
#  ✗ does not restart, rebuild or delete any container, image or volume
#  ✗ does not modify .env, keys, the database, videos or Caddy certificates
set -Eeuo pipefail
[ "$(id -u)" = 0 ] || { echo "Ejecuta como root (sudo -i)"; exit 1; }

REPO_URL="https://github.com/alcasec20-maker/dertevideos-.git"
BRANCH=main
DOMAIN=videos.derteapp.com
HOST_IP=159.89.136.165
APP_DIR=""
ROTATE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --app-dir) APP_DIR="$2"; shift 2 ;;
    --domain) DOMAIN="$2"; shift 2 ;;
    --host) HOST_IP="$2"; shift 2 ;;
    --repo) REPO_URL="$2"; shift 2 ;;
    --rotate-key) ROTATE=1; shift ;;
    *) echo "opción desconocida: $1"; exit 2 ;;
  esac
done
say() { echo -e "\n\033[1m▶ $*\033[0m"; }
ok() { echo "  ✓ $*"; }

say "Dependencias"
command -v git >/dev/null || { apt-get update -qq && apt-get install -y -qq git; }
command -v python3 >/dev/null || { apt-get update -qq && apt-get install -y -qq python3; }
docker compose version >/dev/null || { echo "Docker Compose no está disponible"; exit 1; }
ok "git, python3, docker compose"

say "Localizando el despliegue actual"
read -r PROJECT CFILES < <(docker compose ls -a --format json | python3 -c '
import json,sys
ps=json.load(sys.stdin)
ps=[p for p in ps if "dertevideos" in (p.get("Name","")+p.get("ConfigFiles","")).lower()] or ps
if ps: print(ps[0]["Name"], ps[0]["ConfigFiles"])')
[ -n "${PROJECT:-}" ] || { echo "No encuentro un proyecto Docker Compose en marcha. Usa --app-dir."; exit 1; }
FIRST_CF="${CFILES%%,*}"
if [ -z "$APP_DIR" ]; then
  d="$(dirname "$FIRST_CF")"
  while [ "$d" != "/" ] && [ ! -d "$d/backend" ]; do d="$(dirname "$d")"; done
  [ -d "$d/backend" ] || { echo "No encuentro la carpeta de la app (con backend/). Usa --app-dir."; exit 1; }
  APP_DIR="$d"
fi
APP_DIR="$(cd "$APP_DIR" && pwd)"
REL_CF=""; IFS=',' read -r -a ARR <<<"$CFILES"
for f in "${ARR[@]}"; do REL_CF+="$(realpath --relative-to="$APP_DIR" "$f") "; done
REL_CF="${REL_CF% }"
ok "Proyecto: $PROJECT"; ok "Carpeta: $APP_DIR"; ok "Compose: $REL_CF"
[ -f "$APP_DIR/.env" ] && ok ".env presente (no se toca)" || { echo "  ✗ Falta $APP_DIR/.env"; exit 1; }

say "Copia de seguridad de la carpeta de la app (sin datos de Docker)"
mkdir -p /var/backups/dertevideos && chmod 700 /var/backups/dertevideos
TS="$(date -u +%Y%m%dT%H%M%S)"
tar --exclude='./.git' --exclude='./data' --exclude='__pycache__' -czf "/var/backups/dertevideos/app-$TS.tar.gz" -C "$APP_DIR" .
chmod 600 "/var/backups/dertevideos/app-$TS.tar.gz"
ok "/var/backups/dertevideos/app-$TS.tar.gz"

say "Vinculando la carpeta con GitHub (sin modificar archivos)"
cd "$APP_DIR"
git config --global --add safe.directory "$APP_DIR" 2>/dev/null || true
if [ ! -d .git ]; then
  git init -q
  git remote add origin "$REPO_URL"
  git fetch -q origin "$BRANCH"
  git reset -q "origin/$BRANCH"          # mixed reset: index only, working files untouched
  ok "Repositorio inicializado y enlazado a $REPO_URL"
else
  git remote get-url origin >/dev/null 2>&1 || git remote add origin "$REPO_URL"
  git fetch -q origin "$BRANCH"
  ok "Repositorio existente (origin: $(git remote get-url origin))"
fi

say "Guardando las correcciones propias del servidor"
mkdir -p /etc/dertevideos && chmod 750 /etc/dertevideos
git diff HEAD > "/var/backups/dertevideos/all-local-changes-$TS.patch" || true
git diff --diff-filter=M HEAD -- Dockerfile docker-compose.yml deploy backend/requirements.txt ':(exclude)deploy/ci' > /etc/dertevideos/local.patch || true
chmod 640 /etc/dertevideos/local.patch
if [ -s /etc/dertevideos/local.patch ]; then
  ok "Correcciones detectadas (se reaplicarán en cada despliegue):"
  git diff --stat --diff-filter=M HEAD -- Dockerfile docker-compose.yml deploy backend/requirements.txt ':(exclude)deploy/ci' | sed 's/^/     /'
else
  ok "No hay diferencias en Dockerfile/compose/requirements respecto a GitHub"
fi
OTHER="$(git diff --name-only --diff-filter=M HEAD -- . ':(exclude)Dockerfile' ':(exclude)docker-compose.yml' ':(exclude)deploy' ':(exclude)backend/requirements.txt' | head -20)"
[ -n "$OTHER" ] && { echo "  ℹ Otros archivos difieren de GitHub (código anterior; se actualizará en el primer despliegue):"; sed 's/^/     /' <<<"$OTHER"; }
ok "Copia completa de diferencias: /var/backups/dertevideos/all-local-changes-$TS.patch"

say "Configuración del despliegue"
cat > /etc/dertevideos/deploy.conf <<EOF
# DerteVideos CI/CD — generado por setup-server.sh ($TS). Editable.
APP_DIR="$APP_DIR"
COMPOSE_FILES="$REL_CF"
PROJECT="$PROJECT"
DOMAIN="$DOMAIN"
BRANCH="$BRANCH"
DRAIN_TIMEOUT=7200      # segundos máx. esperando a que los workers terminen su trabajo actual
HEALTH_TIMEOUT=240
KEEP_BACKUPS=10
MIN_FREE_GB=6
LOCAL_PATCH=/etc/dertevideos/local.patch
EOF
chmod 640 /etc/dertevideos/deploy.conf
mkdir -p /var/lib/dertevideos-deploy /var/log/dertevideos-deploy
[ -f /var/lib/dertevideos-deploy/deployed ] || touch /var/lib/dertevideos-deploy/first-deploy-pending
ok "/etc/dertevideos/deploy.conf"

say "Instalando los comandos de despliegue"
git show "origin/$BRANCH:deploy/ci/deploy-runner.sh" > /usr/local/sbin/dertevideos-deploy
git show "origin/$BRANCH:deploy/ci/ssh-gate.sh" > /usr/local/bin/dertevideos-deploy-gate
chown root:root /usr/local/sbin/dertevideos-deploy /usr/local/bin/dertevideos-deploy-gate
chmod 755 /usr/local/sbin/dertevideos-deploy /usr/local/bin/dertevideos-deploy-gate
ok "dertevideos-deploy (root) y dertevideos-deploy-gate"

say "Despliegue automático desde el servidor (no necesita secretos en GitHub)"
cat > /etc/systemd/system/dertevideos-autodeploy.service <<'UNIT'
[Unit]
Description=DerteVideos: despliega origin/main cuando la CI de GitHub ha pasado
After=docker.service network-online.target
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/dertevideos-deploy auto
TimeoutStartSec=4h
UNIT
cat > /etc/systemd/system/dertevideos-autodeploy.timer <<'UNIT'
[Unit]
Description=DerteVideos: comprobar nuevas versiones cada 2 minutos
[Timer]
OnBootSec=3min
OnUnitActiveSec=2min
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now dertevideos-autodeploy.timer >/dev/null
ok "Temporizador activo: cada push a main que pase la CI se despliega solo (logs: /var/log/dertevideos-deploy/)"

say "Usuario de despliegue dvdeploy"
id dvdeploy >/dev/null 2>&1 || useradd -m -s /bin/bash -c "DerteVideos CI deploy" dvdeploy
passwd -l dvdeploy >/dev/null
install -d -m 700 -o dvdeploy -g dvdeploy /home/dvdeploy/.ssh
echo 'dvdeploy ALL=(root) NOPASSWD: /usr/local/sbin/dertevideos-deploy' > /etc/sudoers.d/dertevideos-deploy
chmod 440 /etc/sudoers.d/dertevideos-deploy
visudo -cf /etc/sudoers.d/dertevideos-deploy >/dev/null
ok "Sin contraseña, sin grupo docker, solo puede ejecutar el despliegue"

AK=/home/dvdeploy/.ssh/authorized_keys
PRIV_B64=""
if [ ! -s "$AK" ] || [ $ROTATE = 1 ]; then
  TMP="$(mktemp -d)"; chmod 700 "$TMP"
  ssh-keygen -q -t ed25519 -N "" -C "github-actions-dertevideos" -f "$TMP/key"
  echo "command=\"/usr/local/bin/dertevideos-deploy-gate\",no-agent-forwarding,no-port-forwarding,no-pty,no-X11-forwarding,no-user-rc $(cat "$TMP/key.pub")" > "$AK"
  chown dvdeploy:dvdeploy "$AK"; chmod 600 "$AK"
  PRIV_B64="$(base64 -w0 "$TMP/key")"
  shred -u "$TMP/key" 2>/dev/null || rm -f "$TMP/key"; rm -rf "$TMP"
  ok "Clave nueva generada (la privada solo se muestra abajo y se borra del servidor)"
else
  ok "Clave existente conservada (usa --rotate-key para generar otra)"
fi
if sshd -T 2>/dev/null | grep -qi '^allowusers '; then
  echo "  ⚠ sshd tiene AllowUsers: añade dvdeploy en /etc/ssh/sshd_config y ejecuta: systemctl reload ssh"
fi

KNOWN="$HOST_IP $(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)"

cat <<EOF

════════════════════════════════════════════════════════════════════
 Listo. Nada se ha reiniciado. Crea estos 4 secretos en GitHub:
 Repositorio → Settings → Secrets and variables → Actions → New repository secret
════════════════════════════════════════════════════════════════════

 DEPLOY_HOST
$HOST_IP

 DEPLOY_USER
dvdeploy

 DEPLOY_KNOWN_HOSTS
$KNOWN
EOF
if [ -n "$PRIV_B64" ]; then
cat <<EOF

 DEPLOY_SSH_KEY_B64   (una sola línea larga; cópiala entera)
$PRIV_B64

════════════════════════════════════════════════════════════════════
 Esta clave privada no se guarda en el servidor. Después de copiarla,
 limpia la pantalla con:  clear
EOF
fi
echo
