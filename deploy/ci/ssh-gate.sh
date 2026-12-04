#!/usr/bin/env bash
# Installed as /usr/local/bin/dertevideos-deploy-gate. It is the *only* command the GitHub
# deploy key can run (forced command in ~dvdeploy/.ssh/authorized_keys). It accepts exactly
#   "deploy <40-hex-sha>" | "deploy <sha> --force" | "status"
# and hands it to the root runner via a single-purpose sudo rule. Anything else is refused.
set -euo pipefail
read -r -a ARGS <<<"${SSH_ORIGINAL_COMMAND:-}"
case "${ARGS[0]:-}" in
  status) exec sudo -n /usr/local/sbin/dertevideos-deploy status ;;
  deploy)
    [[ "${ARGS[1]:-}" =~ ^[0-9a-f]{40}$ ]] || { echo "rechazado: sha inválido" >&2; exit 2; }
    if [ "${#ARGS[@]}" -eq 2 ]; then exec sudo -n /usr/local/sbin/dertevideos-deploy deploy "${ARGS[1]}"; fi
    if [ "${#ARGS[@]}" -eq 3 ] && [ "${ARGS[2]}" = "--force" ]; then exec sudo -n /usr/local/sbin/dertevideos-deploy deploy "${ARGS[1]}" --force; fi
    echo "rechazado" >&2; exit 2 ;;
  *) echo "rechazado: esta clave solo puede desplegar DerteVideos" >&2; exit 2 ;;
esac
