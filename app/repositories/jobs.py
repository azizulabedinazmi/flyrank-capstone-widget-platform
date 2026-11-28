from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Job


def add(db: Session, job: Job) -> Job:
    db.add(job)
    return job


def claim_due(db: Session, now: datetime, limit: int, stuck_after: timedelta) -> list[Job]:
    """Pending jobs whose time has come, plus 'running' jobs a crashed worker left behind.

    On Postgres, FOR UPDATE SKIP LOCKED lets several workers run without picking the same job twice.
    """
    q = (
        select(Job)
        .where(
            or_(
                (Job.status == "pending") & (Job.next_run_at <= now),
                (Job.status == "running") & (Job.updated_at <= now - stuck_after),
            )
        )
        .order_by(Job.next_run_at)
        .limit(limit)
    )
    if db.bind.dialect.name == "postgresql":
        q = q.with_for_update(skip_locked=True)
    return list(db.scalars(q))


def list_for_tenant(db: Session, tenant_id: str, status: str | None, limit: int) -> list[Job]:
    q = select(Job).where(Job.tenant_id == tenant_id)
    if status:
        q = q.where(Job.status == status)
    return list(db.scalars(q.order_by(Job.id.desc()).limit(limit)))
