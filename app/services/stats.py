from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.repositories import submissions as repo


def summary(db: Session, tenant_id: str, days: int, widget_id: str | None) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    return {
        "window_days": days,
        "widget_id": widget_id,
        "total_submissions": repo.count(db, tenant_id, since, widget_id),
        "unique_visitors": repo.unique_visitors(db, tenant_id, since, widget_id),
        "by_day": [{"date": d, "count": n} for d, n in repo.by_day(db, tenant_id, since, widget_id)],
        "by_country": [
            {"country_code": cc, "country": c or "Unknown", "count": n}
            for cc, c, n in repo.by_country(db, tenant_id, since, widget_id)
        ],
        "by_widget": [
            {"widget_id": wid, "title": title, "type": wtype, "submissions": n, "spam_blocked": spam}
            for wid, title, wtype, spam, n in repo.by_widget(db, tenant_id, since)
            if widget_id in (None, wid)
        ],
        "notification_jobs": repo.job_status_counts(db, tenant_id),
    }
