from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Widget


def get_for_tenant(db: Session, tenant_id: str, widget_id: str) -> Widget | None:
    return db.scalar(select(Widget).where(Widget.id == widget_id, Widget.tenant_id == tenant_id))


def list_for_tenant(db: Session, tenant_id: str) -> list[Widget]:
    return list(db.scalars(select(Widget).where(Widget.tenant_id == tenant_id).order_by(Widget.created_at)))


def get_public(db: Session, widget_id: str) -> Widget | None:
    """Public lookup by id: only active widgets are visible to the internet."""
    return db.scalar(select(Widget).where(Widget.id == widget_id, Widget.active.is_(True)))


def add(db: Session, widget: Widget) -> Widget:
    db.add(widget)
    return widget


def delete(db: Session, widget: Widget) -> None:
    db.delete(widget)


def increment_spam(db: Session, widget_id: str) -> None:
    # Atomic in SQL, so concurrent bot hits don't lose counts.
    db.execute(update(Widget).where(Widget.id == widget_id).values(spam_blocked=Widget.spam_blocked + 1))
