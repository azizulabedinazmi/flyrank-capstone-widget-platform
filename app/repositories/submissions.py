from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Job, Submission, Widget


def get_by_idempotency_key(db: Session, widget_id: str, key: str) -> Submission | None:
    return db.scalar(
        select(Submission).where(Submission.widget_id == widget_id, Submission.idempotency_key == key)
    )


def add(db: Session, submission: Submission) -> Submission:
    db.add(submission)
    return submission


def get_for_tenant(db: Session, tenant_id: str, submission_id: str) -> Submission | None:
    return db.scalar(select(Submission).where(Submission.id == submission_id, Submission.tenant_id == tenant_id))


def list_for_tenant(
    db: Session, tenant_id: str, widget_id: str | None, limit: int, offset: int
) -> tuple[list[Submission], int]:
    q = select(Submission).where(Submission.tenant_id == tenant_id)
    if widget_id:
        q = q.where(Submission.widget_id == widget_id)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(Submission.created_at.desc()).limit(limit).offset(offset))
    return list(rows), total or 0


# ---------- aggregates for the dashboard (all tenant-scoped) ----------

def _scoped(tenant_id: str, since: datetime, widget_id: str | None):
    conds = [Submission.tenant_id == tenant_id, Submission.created_at >= since]
    if widget_id:
        conds.append(Submission.widget_id == widget_id)
    return conds


def count(db: Session, tenant_id: str, since: datetime, widget_id: str | None) -> int:
    return db.scalar(select(func.count(Submission.id)).where(*_scoped(tenant_id, since, widget_id))) or 0


def unique_visitors(db: Session, tenant_id: str, since: datetime, widget_id: str | None) -> int:
    return db.scalar(
        select(func.count(func.distinct(Submission.ip_hash))).where(*_scoped(tenant_id, since, widget_id))
    ) or 0


def by_day(db: Session, tenant_id: str, since: datetime, widget_id: str | None) -> list[tuple[str, int]]:
    day = func.date(Submission.created_at)
    rows = db.execute(
        select(day, func.count(Submission.id)).where(*_scoped(tenant_id, since, widget_id)).group_by(day).order_by(day)
    )
    return [(str(d), n) for d, n in rows]


def by_country(db: Session, tenant_id: str, since: datetime, widget_id: str | None) -> list[tuple]:
    rows = db.execute(
        select(Submission.country_code, Submission.country, func.count(Submission.id))
        .where(*_scoped(tenant_id, since, widget_id))
        .group_by(Submission.country_code, Submission.country)
        .order_by(func.count(Submission.id).desc())
    )
    return [(cc, c, n) for cc, c, n in rows]


def by_widget(db: Session, tenant_id: str, since: datetime) -> list[tuple]:
    """Every widget of the tenant, including ones with zero submissions (outer join)."""
    sub_count = (
        select(Submission.widget_id, func.count(Submission.id).label("n"))
        .where(Submission.tenant_id == tenant_id, Submission.created_at >= since)
        .group_by(Submission.widget_id)
        .subquery()
    )
    rows = db.execute(
        select(Widget.id, Widget.title, Widget.type, Widget.spam_blocked, func.coalesce(sub_count.c.n, 0))
        .outerjoin(sub_count, sub_count.c.widget_id == Widget.id)
        .where(Widget.tenant_id == tenant_id)
        .order_by(Widget.created_at)
    )
    return list(rows)


def job_status_counts(db: Session, tenant_id: str) -> dict[str, int]:
    rows = db.execute(select(Job.status, func.count(Job.id)).where(Job.tenant_id == tenant_id).group_by(Job.status))
    return {s: n for s, n in rows}
