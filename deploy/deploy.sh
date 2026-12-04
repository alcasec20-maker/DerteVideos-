#!/usr/bin/env bash
# Deploy DerteVideos on an Ubuntu 22.04/24.04 VM (e.g. Hetzner CCX/GEX, OVH, RunPod).
# Usage (on the server, from the project root):  DOMAIN=videos.midominio.com ./deploy/deploy.sh [--gpu]
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "Falta .env en $(pwd). Créalo a partir de .env.example (chmod 600)."; exit 1; }
chmod 600 .env
grep -q '^DV_SECRET_KEY=.\+' .env || echo "DV_SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" >> .env
grep -q '^DV_ENCRYPTION_KEY=.\+' .env || echo "DV_ENCRYPTION_KEY=$(python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())')" >> .env
grep -q '^DV_ENV=' .env && sed -i 's/^DV_ENV=.*/DV_ENV=production/' .env || echo "DV_ENV=production" >> .env
if ! command -v docker >/dev/null; then curl -fsSL https://get.docker.com | sh; fi
PROFILE=""
if [ "${1:-}" = "--gpu" ]; then
  PROFILE="--profile gpu"
  command -v nvidia-ctk >/dev/null || { echo "Instala NVIDIA Container Toolkit para el worker GPU"; exit 1; }
fi
export DOMAIN="${DOMAIN:-localhost}"
docker compose -f deploy/docker-compose.yml $PROFILE up -d --build
echo "Comprobando proveedores (sin consumir créditos)…"
docker compose -f deploy/docker-compose.yml exec -T api python -m dertevideos.providers.check || true
echo "DerteVideos desplegado en https://$DOMAIN"
