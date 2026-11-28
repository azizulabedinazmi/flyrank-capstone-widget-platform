"""Fault injection for proving the fallbacks (probes 4 and 5). Off unless DEV_CONTROLS=true, and even then only
reachable from loopback/private addresses."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import APIError
from app.repositories import flags as flag_repo
from app.schemas import FaultsIn
from app.security import is_private_ip
from app.services.geo import get_enricher
from app.services.ratelimit import limiter

router = APIRouter(prefix="/v1/dev", tags=["dev controls (local only)"])


def _guard(request: Request) -> None:
    if not get_settings().dev_controls:
        raise APIError(404, "not_found", "Not found.")
    host = request.client.host if request.client else ""
    if not is_private_ip(host) and host != "testclient":
        raise APIError(403, "forbidden", "Dev controls are only reachable from a private network.")


@router.get("/faults", dependencies=[Depends(_guard)])
def get_faults(db: Session = Depends(get_db)):
    return {"providers": get_settings().geo_provider_list, "flags": flag_repo.get_all(db)}


@router.post("/faults", dependencies=[Depends(_guard)])
def set_faults(body: FaultsIn, db: Session = Depends(get_db)):
    """Example: {"geo_mock_a": "down"} or {"notifier": "fail"}. Setting anything clears the geo cache."""
    values = {k: v for k, v in body.model_dump(exclude_none=True).items()}
    flag_repo.set_many(db, values)
    db.commit()
    get_enricher().clear_cache()
    return {"providers": get_settings().geo_provider_list, "flags": flag_repo.get_all(db)}


@router.post("/reset-rate-limits", dependencies=[Depends(_guard)])
def reset_rate_limits():
    limiter.reset()
    return {"ok": True}
