import secrets

from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import APIError
from app.models import Widget
from app.repositories import widgets as repo
from app.schemas import WidgetCreate, WidgetOut, WidgetUpdate


def new_widget_id() -> str:
    return "wdg_" + secrets.token_hex(6)


def script_url(widget_id: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/widget.js?id={widget_id}"


def embed_snippet(widget_id: str) -> str:
    return f'<script src="{script_url(widget_id)}" async></script>'


def to_out(w: Widget) -> WidgetOut:
    return WidgetOut(
        id=w.id, type=w.type, title=w.title, description=w.description, fields=w.fields,
        button_text=w.button_text, display=w.display, allowed_origins=w.allowed_origins,
        notify_email=w.notify_email, webhook_url=w.webhook_url, active=w.active,
        config_version=w.config_version, spam_blocked=w.spam_blocked,
        created_at=w.created_at, updated_at=w.updated_at, embed_snippet=embed_snippet(w.id),
    )


def public_config(w: Widget) -> dict:
    """What the browser needs to render, and nothing else: no emails, webhooks or tenant ids."""
    return {
        "id": w.id,
        "type": w.type,
        "title": w.title,
        "description": w.description,
        "fields": [
            {k: f[k] for k in ("name", "label", "type", "required", "max_length")} for f in w.fields
        ],
        "button_text": w.button_text,
        "display": w.display,
        "version": w.config_version,
    }


def create(db: Session, tenant_id: str, data: WidgetCreate) -> Widget:
    w = Widget(
        id=new_widget_id(), tenant_id=tenant_id, type=data.type, title=data.title,
        description=data.description, fields=[f.model_dump() for f in data.fields],
        button_text=data.button_text, display=data.display.model_dump(),
        allowed_origins=data.allowed_origins, notify_email=data.notify_email,
        webhook_url=data.webhook_url, active=data.active, config_version=1, spam_blocked=0,
    )
    repo.add(db, w)
    db.commit()
    db.refresh(w)
    return w


def get_owned(db: Session, tenant_id: str, widget_id: str) -> Widget:
    w = repo.get_for_tenant(db, tenant_id, widget_id)
    if w is None:
        # 404 (not 403) for other tenants' widgets: don't confirm that the id exists.
        raise APIError(404, "not_found", "Widget not found.")
    return w


def update(db: Session, tenant_id: str, widget_id: str, data: WidgetUpdate) -> Widget:
    w = get_owned(db, tenant_id, widget_id)
    changes = data.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if key == "fields":
            value = [f.model_dump() for f in data.fields]
        elif key == "display":
            value = data.display.model_dump()
        setattr(w, key, value)
    w.config_version += 1  # new ETag, so cached configs refresh
    db.commit()
    db.refresh(w)
    return w


def delete(db: Session, tenant_id: str, widget_id: str) -> None:
    w = get_owned(db, tenant_id, widget_id)
    repo.delete(db, w)
    db.commit()
