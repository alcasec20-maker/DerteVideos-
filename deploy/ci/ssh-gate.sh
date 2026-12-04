#!/usr/bin/env bash
# Installed as /usr/local/bin/dertevideos-deploy-gate. It is the ONLY command the GitHub deploy key can run
# (forced command in ~dvdeploy/.ssh/authorized_keys; no shell, no port forwarding, no PTY). Each request is
# validated against a strict whitelist and passed to the root runner through a single-purpose sudo rule.
set -euo pipefail
read -r -a A <<<"${SSH_ORIGINAL_COMMAND:-}"
R=/usr/local/sbin/dertevideos-deploy
sha() { [[ "${1:-}" =~ ^[0-9a-f]{40}$ ]]; }
tgt() { [[ "${1:-}" == production || "${1:-}" == staging ]]; }
deny() { echo "rechazado: ${1:-orden no permitida}" >&2; exit 2; }
case "${A[0]:-}" in
  deploy)   sha "${A[1]:-}" || deny "sha inválido"
            if [ "${#A[@]}" -eq 2 ]; then exec sudo -n "$R" deploy "${A[1]}"; fi
            [ "${#A[@]}" -eq 3 ] && [ "${A[2]}" = "--force" ] && exec sudo -n "$R" deploy "${A[1]}" --force; deny ;;
  staging)  sha "${A[1]:-}" && [ "${#A[@]}" -eq 2 ] && exec sudo -n "$R" staging "${A[1]}"; deny ;;
  rollback|status|verify|diag)
            tgt "${A[1]:-}" && [ "${#A[@]}" -eq 2 ] && exec sudo -n "$R" "${A[0]}" "${A[1]}"; deny ;;
  logs)     tgt "${A[1]:-}" && [[ "${A[2]:-}" =~ ^(api|worker|caddy|worker-gpu)$ ]] && [[ "${A[3]:-}" =~ ^[0-9]{1,4}$ ]] && [ "${#A[@]}" -eq 4 ] \
              && exec sudo -n "$R" logs "${A[1]}" "${A[2]}" "${A[3]}"; deny ;;
  *) deny "esta clave solo puede desplegar y consultar DerteVideos" ;;
esac
