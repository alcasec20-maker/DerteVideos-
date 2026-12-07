#!/usr/bin/env bash
# DerteVideos — one-time setup of an ISOLATED staging environment on the production VM. Run as root:
#   curl -fsSL https://raw.githubusercontent.com/alcasec20-maker/dertevideos-/main/deploy/staging/setup-staging.sh -o /root/dv-staging.sh
#   bash /root/dv-staging.sh
#
# Result: https://dv-staging.<ip>.sslip.io (HTTPS, protected with a user/password), running the `staging`
# code, updated by GitHub Actions after every push to main.
# Isolation: own folder (/opt/dertevideos-staging), own database & files (volume dertevideos-staging_stagingdata),
# own session/encryption keys, own .env.staging. Production .env is only READ (provider keys copied).
# Production containers are not restarted; Caddy is reloaded gracefully (certificates kept).
set -Eeuo pipefail
[ "$(id -u)" = 0 ] || { echo "Ejecuta como root"; exit 1; }
REPO_URL="https://github.com/alcasec20-maker/dertevideos-.git"
DIR=/opt/dertevideos-staging
say() { echo -e "\n\033[1m▶ $*\033[0m"; }
ok() { echo "  ✓ $*"; }

say "Localizando producción (solo lectura)"
CADDY="$(docker ps --filter label=com.docker.compose.service=caddy --format '{{.Names}}' | head -1)"
[ -n "$CADDY" ] || { echo "No encuentro el contenedor de Caddy de producción"; exit 1; }
PROD_NET="$(docker inspect -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}' "$CADDY" | awk '{print $1}')"
CADDYFILE="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/caddy/Caddyfile"}}{{.Source}}{{end}}{{end}}' "$CADDY")"
PROD_ENV="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$CADDY")/../.env"
[ -f "$PROD_ENV" ] || PROD_ENV="$(dirname "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$CADDY")")/.env"
[ -f "$PROD_ENV" ] || { echo "No encuentro el .env de producción"; exit 1; }
[ -f "$CADDYFILE" ] || { echo "No encuentro el Caddyfile montado en Caddy"; exit 1; }
IP="$(curl -fsS -m 10 https://api.ipify.org || hostname -I | awk '{print $1}')"
HOST="dv-staging.${IP//./-}.sslip.io"
ok "Caddy: $CADDY · red: $PROD_NET · Caddyfile: $CADDYFILE"
ok "Producción .env (solo lectura): $PROD_ENV"
ok "Dirección de pruebas: https://$HOST"

say "Código (rama main)"
command -v git >/dev/null || apt-get install -y -qq git
if [ -d "$DIR/.git" ]; then git -C "$DIR" fetch -q origin && git -C "$DIR" reset -q --hard origin/main
else git clone -q -b main "$REPO_URL" "$DIR"; fi
ok "$(git -C "$DIR" log --oneline -1)"

say "Configuración aislada (.env.staging)"
if [ ! -f "$DIR/.env.staging" ]; then
  umask 077
  {
    echo "# Generado por setup-staging.sh — entorno de PRUEBAS. Claves de proveedores copiadas de producción."
    echo "DV_ENV=staging"
    echo "DV_DATA_DIR=/data"
    echo "DV_SECRET_KEY=$(openssl rand -base64 48 | tr -d '\n/+=' | head -c 64)"
    echo "DV_ENCRYPTION_KEY=$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
    echo "DV_MAX_HEAVY_RENDERS=1"
    echo "DV_FFMPEG_THREADS=1"
    echo "DV_BLENDER_THREADS=1"
    echo "DV_BLENDER_MAX_HEIGHT=540"
    grep -E '^(ANTHROPIC_API_KEY|CLAUDE_API_KEY|OPENAI_API_KEY|ELEVENLABS_API_KEY|PIXABAY_API_KEY|PEXELS_API_KEY|RUNWAYML_API_SECRET|RUNWAY_API_KEY|YOUTUBE_API_KEY|ANTHROPIC_AGENT_ID|ANTHROPIC_ENVIRONMENT_ID|CLAUDE_MODEL|DV_CLAUDE_MODEL)=' "$PROD_ENV" || true
  } > "$DIR/.env.staging"
  chmod 600 "$DIR/.env.staging"
  ok "Creado (claves de sesión y cifrado propias; base de datos propia)"
else
  ok "Ya existía: se conserva"
fi
grep -qE '^(ANTHROPIC_API_KEY|CLAUDE_API_KEY)=.+' "$DIR/.env.staging" || echo "  ⚠ El .env de producción no tiene ANTHROPIC_API_KEY: guárdala en Ajustes del entorno de pruebas"

say "Acceso con contraseña (el entorno usa tus claves reales)"
PASS_FILE=/etc/dertevideos/staging-access
mkdir -p /etc/dertevideos
if [ ! -f "$PASS_FILE" ]; then
  PASS="$(openssl rand -base64 18 | tr -d '/+=' | head -c 16)"
  HASH="$(docker exec "$CADDY" caddy hash-password --plaintext "$PASS")"
  printf "user=derte\npassword='%s'\nhash='%s'\n" "$PASS" "$HASH" > "$PASS_FILE"; chmod 600 "$PASS_FILE"
fi
. "$PASS_FILE"

say "Ruta HTTPS en Caddy (recarga sin reiniciar)"
if ! grep -q "dertevideos-staging-api" "$CADDYFILE"; then
  cp "$CADDYFILE" "/etc/dertevideos/Caddyfile.backup-$(date +%Y%m%d%H%M%S)"
  cat >> "$CADDYFILE" <<EOF

# --- DerteVideos STAGING (añadido por setup-staging.sh) ---
$HOST {
	encode zstd gzip
	basic_auth {
		$user $hash
	}
	request_body {
		max_size 2GB
	}
	reverse_proxy dertevideos-staging-api:8000 {
		transport http {
			read_timeout 30m
			write_timeout 30m
		}
	}
}
EOF
  ok "Bloque añadido (copia del Caddyfile en /etc/dertevideos/)"
else
  ok "La ruta ya existía"
fi
# keep the block across production deploys (they re-apply server-local changes from local.patch)
if [ -d /etc/dertevideos ] && [ -f /etc/dertevideos/deploy.conf ]; then
  . /etc/dertevideos/deploy.conf
  (cd "$APP_DIR" && git diff --diff-filter=M HEAD -- Dockerfile docker-compose.yml deploy backend/requirements.txt ':(exclude)deploy/ci' > /etc/dertevideos/local.patch) || true
  ok "Incluido en las correcciones locales que conserva el despliegue de producción"
fi

say "Construyendo y arrancando el entorno de pruebas"
printf 'STAGING_DIR=%s\nPROD_NETWORK=%s\nSTAGING_HOST=%s\n' "$DIR" "$PROD_NET" "$HOST" > /etc/dertevideos/staging.conf
systemctl disable --now dertevideos-staging.timer >/dev/null 2>&1 || true
rm -f /etc/systemd/system/dertevideos-staging.{service,timer} /usr/local/sbin/dertevideos-staging-update; systemctl daemon-reload
if [ -x /usr/local/sbin/dertevideos-deploy ]; then
  /usr/local/sbin/dertevideos-deploy staging "$(git -C "$DIR" rev-parse HEAD)" || echo "  ⚠ El primer despliegue de staging falló; GitHub lo reintentará en el próximo push"
else
  cd "$DIR"; git rev-parse HEAD > backend/dertevideos/BUILD_SHA; chmod 644 backend/dertevideos/BUILD_SHA; export PROD_NETWORK="$PROD_NET"
  nice -n 15 docker compose -f deploy/docker-compose.staging.yml build && docker compose -f deploy/docker-compose.staging.yml up -d
fi
docker exec "$CADDY" caddy reload --config /etc/caddy/Caddyfile
ok "Caddy recargado (sin reiniciar)"

say "Comprobando"
for i in $(seq 1 30); do
  code="$(curl -s -o /dev/null -w '%{http_code}' -u "$user:$password" "https://$HOST/healthz" || true)"
  [ "$code" = 200 ] && break; sleep 4
done
[ "$code" = 200 ] && ok "https://$HOST responde" || echo "  ⚠ Aún no responde (el certificado puede tardar 1–2 min): curl -u $user:… https://$HOST/healthz"

cat <<EOF

════════════════════════════════════════════════════════════════
 ENTORNO DE PRUEBAS LISTO (aislado de producción)
   Dirección:  https://$HOST
   Usuario:    $user
   Contraseña: $password
 Después: crea una cuenta nueva en la app (la base de datos es independiente).
 Se actualiza solo con cada push a main (GitHub Actions).
════════════════════════════════════════════════════════════════
EOF
