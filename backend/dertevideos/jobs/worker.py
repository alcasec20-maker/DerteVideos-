"""Worker process: `python -m dertevideos.jobs.worker`.

Run N of these (one per CPU-heavy slot). In the cloud each worker is a
container; GPU workers will filter on job types that need a GPU.
"""
from __future__ import annotations

import logging
import os
import signal
import socket
import time
import traceback

from ..services import Context, build_context
from .handlers import HANDLERS, PermanentError
from .queue import JobCancelled

log = logging.getLogger("dertevideos.worker")


def process_one(ctx: Context, worker_id: str, types: set[str] | None = None) -> bool:
    job = ctx.queue.claim(worker_id, types)
    if not job:
        return False
    jid = job["id"]
    job = ctx.queue.get(jid)
    handler = HANDLERS.get(job["type"])
    log.info("job %s (%s) attempt %s", jid, job["type"], job["attempts"])

    def hb(progress=None, stage=None):
        ctx.queue.heartbeat(jid, progress, stage)

    if handler is None:
        ctx.queue.fail(jid, f"tipo de trabajo desconocido: {job['type']}", retryable=False)
        return True
    try:
        result = handler(ctx, job, hb)
        ctx.queue.succeed(jid, result or {})
    except JobCancelled:
        log.info("job %s cancelled", jid)
    except PermanentError as e:
        ctx.queue.fail(jid, str(e), retryable=False)
        _notify_failure(ctx, job, str(e))
    except Exception as e:  # noqa: BLE001 — retry unexpected failures
        msg = f"{type(e).__name__}: {e}"
        log.error("job %s failed: %s\n%s", jid, msg, traceback.format_exc())
        if ctx.queue.fail(jid, msg) == "failed":
            _notify_failure(ctx, job, msg)
    return True


def _notify_failure(ctx: Context, job: dict, msg: str) -> None:
    if job.get("owner_id"):
        ctx.db.notify(job["owner_id"], "job_failed", f"Falló: {job['type']}", msg[:500],
                      link=f"/#/project/{job['project_id']}" if job.get("project_id") else None)


def run_forever(poll_interval: float = 1.0) -> None:
    logging.basicConfig(level=os.environ.get("DV_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    ctx = build_context()
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    stop = False

    def _stop(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    log.info("worker %s started", worker_id)
    from .. import diagnostics
    last_report = 0.0
    types = {t.strip() for t in os.environ.get("DV_WORKER_JOB_TYPES", "").split(",") if t.strip()} or None
    while not stop:
        if time.time() - last_report > 60:        # cross-container diagnostics (no secret values)
            try:
                diagnostics.report(ctx, "worker")
            except Exception:  # noqa: BLE001
                log.exception("diagnostics report failed")
            last_report = time.time()
        try:
            if not process_one(ctx, worker_id, types):
                time.sleep(poll_interval)
        except Exception:  # noqa: BLE001
            log.exception("worker loop error")
            time.sleep(poll_interval * 5)


if __name__ == "__main__":
    run_forever()
