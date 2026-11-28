"""Background worker: runs notification jobs off the request path.

    python -m app.worker

Each job: pending -> running -> done. On error it goes back to pending with exponential backoff
(base * 2^(attempt-1) seconds). After max_attempts it becomes 'dead' and an ALERT is raised (error log + optional
alert webhook). Sending is idempotent per submission: the unique (kind, submission_id) index means one job per lead.
"""

import logging
import signal
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import Job, Submission, Widget
from app.repositories import jobs as job_repo
from app.services.notifier import notify_new_submission

log = logging.getLogger("app.worker")

STUCK_AFTER = timedelta(minutes=5)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def raise_alert(job: Job) -> None:
    msg = f"ALERT job {job.id} ({job.kind}) for submission {job.submission_id} is dead after {job.attempts} attempts: {job.last_error}"
    log.error(msg)
    url = get_settings().alert_webhook_url
    if url:
        try:
            httpx.post(url, json={"text": msg, "job_id": job.id}, timeout=5)
        except Exception:  # the alert channel failing must not crash the worker
            log.exception("alert webhook failed")


def _run(db: Session, job: Job) -> None:
    sub = db.get(Submission, job.submission_id)
    if sub is None:  # submission (or its widget) was deleted in the meantime: nothing to notify
        return
    widget = db.get(Widget, sub.widget_id)
    if widget is None:
        return
    if job.kind == "notify":
        notify_new_submission(db, sub, widget)
    else:
        raise ValueError(f"unknown job kind {job.kind}")


def run_once(db: Session, limit: int = 10) -> int:
    """Process the jobs that are due right now. Returns how many were attempted."""
    s = get_settings()
    jobs = job_repo.claim_due(db, _now(), limit, STUCK_AFTER)
    for job in jobs:
        job.status = "running"
        job.attempts += 1
    db.commit()

    for job in jobs:
        try:
            _run(db, job)
        except Exception as exc:
            db.rollback()
            job.last_error = f"{type(exc).__name__}: {exc}"[:2000]
            if job.attempts >= job.max_attempts:
                job.status = "dead"
                db.commit()
                raise_alert(job)
            else:
                delay = s.job_backoff_base_sec * (2 ** (job.attempts - 1))
                job.status = "pending"
                job.next_run_at = _now() + timedelta(seconds=delay)
                db.commit()
                log.warning("job %s failed (attempt %d/%d), retry in %.0fs: %s",
                            job.id, job.attempts, job.max_attempts, delay, job.last_error)
        else:
            job.status = "done"
            job.last_error = None
            db.commit()
            log.info("job %s done (attempt %d)", job.id, job.attempts)
    return len(jobs)


def loop(stop: threading.Event) -> None:
    poll = get_settings().worker_poll_sec
    log.info("worker started, polling every %.1fs", poll)
    while not stop.is_set():
        try:
            with SessionLocal() as db:
                n = run_once(db)
        except Exception:
            log.exception("worker iteration failed")
            n = 0
        if n == 0:
            stop.wait(poll)


def main() -> None:
    logging.basicConfig(level=get_settings().log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    loop(stop)
    log.info("worker stopped")


if __name__ == "__main__":
    main()
