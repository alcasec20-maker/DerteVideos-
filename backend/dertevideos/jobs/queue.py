"""Durable job queue backed by the database.

Design: jobs are rows. A worker claims the highest-priority runnable job with a
single atomic UPDATE ... RETURNING, holds a lease (locked_at) and heartbeats
progress. Jobs whose lease expired (worker crash) are reclaimed. Failures are
retried with exponential backoff up to max_attempts.

On Postgres the claim becomes `... FOR UPDATE SKIP LOCKED`; the semantics are
identical. A Redis/BullMQ queue can replace this later behind the same API.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..db import Database, dumps, loads, new_id, now_iso


class JobCancelled(Exception):
    pass


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="milliseconds")


class JobQueue:
    def __init__(self, db: Database, lease_seconds: int = 600):
        self.db = db
        self.lease_seconds = lease_seconds

    def enqueue(self, type_: str, payload: dict, *, project_id: str | None = None, owner_id: str | None = None,
                priority: int = 0, max_attempts: int = 3, run_after: str | None = None) -> str:
        jid = new_id("job_")
        now = now_iso()
        self.db.insert("jobs", {
            "id": jid, "project_id": project_id, "owner_id": owner_id, "type": type_, "status": "queued",
            "priority": priority, "payload_json": dumps(payload), "result_json": "{}", "progress": 0,
            "stage": "en cola", "attempts": 0, "max_attempts": max_attempts, "error": None,
            "run_after": run_after or now, "locked_by": None, "locked_at": None, "created_at": now,
            "started_at": None, "finished_at": None,
        })
        return jid

    def claim(self, worker_id: str, types: set[str] | None = None) -> dict | None:
        """types: restrict this worker to some job types (DV_WORKER_JOB_TYPES), e.g. a dedicated GPU worker."""
        now = datetime.now(timezone.utc)
        stale = _iso(now - timedelta(seconds=self.lease_seconds))
        with self.db.tx() as c:
            # Recover jobs held by dead workers.
            c.execute(
                "UPDATE jobs SET status='queued', locked_by=NULL, locked_at=NULL, stage='reintentando tras caída del worker' "
                "WHERE status='running' AND locked_at < ?", (stale,))
            row = c.execute(
                "UPDATE jobs SET status='running', locked_by=?, locked_at=?, attempts=attempts+1, "
                "started_at=COALESCE(started_at, ?), stage='iniciando' "
                "WHERE id = (SELECT id FROM jobs WHERE status='queued' AND run_after <= ? " + (
                    f"AND type IN ({','.join('?' * len(types))}) " if types else "") +
                "            ORDER BY priority DESC, created_at ASC LIMIT 1) "
                "RETURNING *", (worker_id, _iso(now), _iso(now), _iso(now), *(sorted(types) if types else []))).fetchone()
        return dict(row) if row else None

    def heartbeat(self, job_id: str, progress: float | None = None, stage: str | None = None) -> None:
        """Refresh the lease; raises JobCancelled if the user cancelled the job."""
        row = self.db.one("SELECT status FROM jobs WHERE id=?", (job_id,))
        if row and row["status"] == "cancelled":
            raise JobCancelled(job_id)
        sets, params = ["locked_at=?"], [now_iso()]
        if progress is not None:
            sets.append("progress=?"); params.append(max(0.0, min(1.0, progress)))
        if stage is not None:
            sets.append("stage=?"); params.append(stage)
        self.db.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=? AND status='running'", (*params, job_id))

    def succeed(self, job_id: str, result: dict) -> None:
        self.db.execute(
            "UPDATE jobs SET status='succeeded', progress=1, stage='completado', result_json=?, finished_at=?, "
            "locked_by=NULL, locked_at=NULL, error=NULL WHERE id=?", (dumps(result), now_iso(), job_id))

    def fail(self, job_id: str, error: str, *, retryable: bool = True) -> str:
        job = self.db.one("SELECT attempts, max_attempts FROM jobs WHERE id=?", (job_id,))
        if job and retryable and job["attempts"] < job["max_attempts"]:
            delay = min(300, 5 * 2 ** (job["attempts"] - 1))
            run_after = _iso(datetime.now(timezone.utc) + timedelta(seconds=delay))
            self.db.execute(
                "UPDATE jobs SET status='queued', error=?, run_after=?, locked_by=NULL, locked_at=NULL, "
                "stage=? WHERE id=?", (error[:4000], run_after, f"reintento en {delay}s", job_id))
            return "queued"
        self.db.execute(
            "UPDATE jobs SET status='failed', error=?, finished_at=?, locked_by=NULL, locked_at=NULL, stage='fallido' "
            "WHERE id=?", (error[:4000], now_iso(), job_id))
        return "failed"

    def cancel(self, job_id: str) -> bool:
        n = self.db.execute(
            "UPDATE jobs SET status='cancelled', finished_at=?, stage='cancelado' "
            "WHERE id=? AND status IN ('queued','running')", (now_iso(), job_id))
        return n > 0

    def get(self, job_id: str) -> dict | None:
        job = self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if job:
            job["payload"] = loads(job.pop("payload_json"))
            job["result"] = loads(job.pop("result_json"))
        return job
