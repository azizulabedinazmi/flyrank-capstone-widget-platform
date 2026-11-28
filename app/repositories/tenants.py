from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Tenant


def get_by_key_hash(db: Session, key_hash: str) -> Tenant | None:
    return db.scalar(select(Tenant).where(Tenant.api_key_hash == key_hash))


def get(db: Session, tenant_id: str) -> Tenant | None:
    return db.get(Tenant, tenant_id)


def add(db: Session, tenant: Tenant) -> Tenant:
    db.add(tenant)
    return tenant
