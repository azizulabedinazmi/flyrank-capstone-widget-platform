from fastapi import APIRouter, Depends, Path, Response
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Tenant
from app.repositories import widgets as repo
from app.schemas import EmbedOut, WidgetCreate, WidgetOut, WidgetUpdate
from app.security import current_tenant
from app.services import widgets as svc

router = APIRouter(prefix="/v1/widgets", tags=["widgets (authenticated)"])

WidgetId = Path(pattern=r"^[A-Za-z0-9_-]{1,40}$")


@router.post("", response_model=WidgetOut, status_code=201)
def create_widget(body: WidgetCreate, tenant: Tenant = Depends(current_tenant), db: Session = Depends(get_db)):
    return svc.to_out(svc.create(db, tenant.id, body))


@router.get("", response_model=list[WidgetOut])
def list_widgets(tenant: Tenant = Depends(current_tenant), db: Session = Depends(get_db)):
    return [svc.to_out(w) for w in repo.list_for_tenant(db, tenant.id)]


@router.get("/{widget_id}", response_model=WidgetOut)
def get_widget(widget_id: str = WidgetId, tenant: Tenant = Depends(current_tenant), db: Session = Depends(get_db)):
    return svc.to_out(svc.get_owned(db, tenant.id, widget_id))


@router.patch("/{widget_id}", response_model=WidgetOut)
def update_widget(body: WidgetUpdate, widget_id: str = WidgetId, tenant: Tenant = Depends(current_tenant),
                  db: Session = Depends(get_db)):
    return svc.to_out(svc.update(db, tenant.id, widget_id, body))


@router.delete("/{widget_id}", status_code=204)
def delete_widget(widget_id: str = WidgetId, tenant: Tenant = Depends(current_tenant), db: Session = Depends(get_db)):
    svc.delete(db, tenant.id, widget_id)
    return Response(status_code=204)


@router.get("/{widget_id}/embed", response_model=EmbedOut)
def embed(widget_id: str = WidgetId, tenant: Tenant = Depends(current_tenant), db: Session = Depends(get_db)):
    w = svc.get_owned(db, tenant.id, widget_id)
    return EmbedOut(widget_id=w.id, snippet=svc.embed_snippet(w.id), script_url=svc.script_url(w.id))
