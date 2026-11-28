import secrets

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import APIError
from app.models import Tenant
from app.repositories import tenants as tenant_repo
from app.schemas import TenantCreate, TenantCreated, TenantOut
from app.security import client_ip, current_tenant, generate_api_key, hash_api_key
from app.services.ratelimit import limiter

router = APIRouter(prefix="/v1", tags=["account"])


@router.post("/tenants", response_model=TenantCreated, status_code=201)
def sign_up(body: TenantCreate, request: Request, db: Session = Depends(get_db)):
    """Create a tenant and get its API key. The key is returned once; only its hash is stored."""
    s = get_settings()
    ok, retry = limiter.hit(f"signup:{client_ip(request)}", s.rl_signup_burst, s.rl_signup_refill_per_sec)
    if not ok:
        raise APIError(429, "rate_limited", "Too many sign-ups from this address.", headers={"Retry-After": str(retry)})
    key = generate_api_key()
    tenant = tenant_repo.add(db, Tenant(id="ten_" + secrets.token_hex(6), name=body.name, api_key_hash=hash_api_key(key)))
    db.commit()
    return TenantCreated(tenant_id=tenant.id, name=tenant.name, api_key=key)


@router.get("/me", response_model=TenantOut)
def me(tenant: Tenant = Depends(current_tenant)):
    return TenantOut(tenant_id=tenant.id, name=tenant.name)
