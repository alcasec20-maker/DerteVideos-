#!/usr/bin/env bash
# DerteVideos — ÚNICO script de instalación inicial en el servidor de DigitalOcean (ejecutar una vez como root):
#
#   curl -fsSL https://raw.githubusercontent.com/alcasec20-maker/dertevideos-/main/deploy/install.sh | bash
#
# 1. Pipeline de producción: usuario dvdeploy (sin contraseña ni grupo docker), clave SSH restringida a
#    órdenes de despliegue/consulta, despliegue con drenado de workers, copia de la BD, comprobaciones,
#    rollback automático y verificación real. Conserva .env, claves, volúmenes y certificados.
# 2. Entorno de pruebas aislado (staging) con HTTPS y contraseña, en el mismo servidor.
# No reinicia producción. Después, todo se maneja desde GitHub Actions.
set -Eeuo pipefail
[ "$(id -u)" = 0 ] || { echo "Ejecuta como root (sudo -i)"; exit 1; }
RAW=https://raw.githubusercontent.com/alcasec20-maker/dertevideos-/main
T="$(mktemp -d)"
curl -fsSL "$RAW/deploy/ci/setup-server.sh" -o "$T/setup-server.sh"
curl -fsSL "$RAW/deploy/staging/setup-staging.sh" -o "$T/setup-staging.sh"
# --rotate-key: always issue a fresh deploy key (the private part is shown once and never stored on the server)
bash "$T/setup-server.sh" --rotate-key "$@" </dev/null
bash "$T/setup-staging.sh" </dev/null
rm -rf "$T"
cat <<'MSG'

════════════════════════════════════════════════════════════════════
 INSTALACIÓN COMPLETA
 Crea en GitHub (repositorio → Settings → Secrets and variables → Actions
 → New repository secret) los 4 secretos mostrados arriba:
   DEPLOY_HOST · DEPLOY_USER · DEPLOY_KNOWN_HOSTS · DEPLOY_SSH_KEY_B64
 Desde ese momento:
   · cada push a main → tests → despliegue automático en staging
   · producción → GitHub → Actions → «Aprobar producción» → Run workflow
   · logs, diagnóstico, verificación y rollback → Actions → «Operaciones»
════════════════════════════════════════════════════════════════════
MSG
