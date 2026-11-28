"""Tenant API keys: generated once, shown once, stored only as SHA-256."""

import hashlib
import ipaddress
import secrets

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import APIError
from app.models import Tenant
from app.repositories import tenants as tenant_repo

KEY_PREFIX = "lcp_"


def generate_api_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def hash_ip(ip: str) -> str:
    return hashlib.sha256((get_settings().ip_hash_salt + ":" + ip).encode()).hexdigest()


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            candidate = fwd.split(",")[0].strip()
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    return request.client.host if request.client else "0.0.0.0"


def is_private_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return addr.is_private or addr.is_loopback or addr.is_link_local


_UNAUTH = {"WWW-Authenticate": "Bearer"}


def current_tenant(request: Request, db: Session = Depends(get_db)) -> Tenant:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.startswith(KEY_PREFIX):
        raise APIError(401, "unauthorized", "Missing or malformed API key. Send 'Authorization: Bearer lcp_...'.",
                       headers=_UNAUTH)
    tenant = tenant_repo.get_by_key_hash(db, hash_api_key(token.strip()))
    if tenant is None:
        raise APIError(401, "unauthorized", "Invalid API key.", headers=_UNAUTH)
    return tenant
