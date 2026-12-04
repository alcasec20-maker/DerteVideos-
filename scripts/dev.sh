#!/usr/bin/env bash
# Local dev: API on :8000 + one worker. Ctrl-C stops both.
set -euo pipefail
cd "$(dirname "$0")/../backend"
if [ -f ../.env ]; then set -a; . ../.env; set +a; fi
export DV_DATA_DIR="${DV_DATA_DIR:-../data}"
python -m dertevideos.jobs.worker & WORKER=$!
trap 'kill $WORKER 2>/dev/null' EXIT
python -m uvicorn dertevideos.api.app:create_app --factory --host 127.0.0.1 --port "${PORT:-8000}"
