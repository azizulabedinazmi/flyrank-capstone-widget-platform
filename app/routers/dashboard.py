from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Tenant
from app.repositories import jobs as job_repo
from app.repositories import submissions as sub_repo
from app.schemas import SubmissionOut
from app.security import current_tenant
from app.services import stats
from app.services import widgets as widget_svc

router = APIRouter(prefix="/v1/dashboard", tags=["dashboard (authenticated)"])


@router.get("/summary")
def summary(
    days: int = Query(default=30, ge=1, le=365),
    widget_id: str | None = Query(default=None, max_length=40),
    tenant: Tenant = Depends(current_tenant),
    db: Session = Depends(get_db),
):
    """Counts over time, per-widget stats, geo breakdown, notification job health."""
    if widget_id:
        widget_svc.get_owned(db, tenant.id, widget_id)  # 404 for another tenant's widget
    return stats.summary(db, tenant.id, days, widget_id)


@router.get("/submissions")
def list_submissions(
    widget_id: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(current_tenant),
    db: Session = Depends(get_db),
):
    if widget_id:
        widget_svc.get_owned(db, tenant.id, widget_id)
    rows, total = sub_repo.list_for_tenant(db, tenant.id, widget_id, limit, offset)
    return {
        "total": total, "limit": limit, "offset": offset,
        "items": [SubmissionOut.model_validate(r, from_attributes=True).model_dump(mode="json") for r in rows],
    }


@router.get("/jobs")
def list_jobs(
    status: Literal["pending", "running", "done", "dead"] | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    tenant: Tenant = Depends(current_tenant),
    db: Session = Depends(get_db),
):
    """Notification jobs (the background side effects): see retries and dead jobs."""
    return [
        {"id": j.id, "kind": j.kind, "submission_id": j.submission_id, "status": j.status, "attempts": j.attempts,
         "max_attempts": j.max_attempts, "next_run_at": j.next_run_at, "last_error": j.last_error}
        for j in job_repo.list_for_tenant(db, tenant.id, status, limit)
    ]
