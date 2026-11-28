"""The hardened submission path. Order matters: cheapest rejection first, external calls last."""

import logging
import re
import uuid
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import APIError
from app.models import Job, Submission, Widget
from app.repositories import flags as flag_repo
from app.repositories import submissions as repo
from app.repositories import widgets as widget_repo
from app.schemas import EMAIL_RE, TEL_RE, SubmissionIn
from app.security import hash_ip
from app.services.geo import get_enricher
from app.services.ratelimit import limiter

log = logging.getLogger("app.submissions")

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,100}$")


@dataclass
class RequestMeta:
    ip: str
    origin: str | None
    user_agent: str | None
    idempotency_key: str | None


@dataclass
class SubmitResult:
    submission_id: str
    message: str
    replayed: bool = False
    dropped_as_spam: bool = False


def _rate_limited(retry_after: int, scope: str) -> APIError:
    return APIError(
        429, "rate_limited", f"Too many submissions ({scope}). Try again in {retry_after}s.",
        headers={"Retry-After": str(retry_after)},
    )


def check_ip_limit(ip: str) -> None:
    """Runs before any DB work, so a flood of junk (even with random widget ids) is cheap to turn away."""
    s = get_settings()
    ok, retry = limiter.hit(f"ip:{ip}", s.rl_ip_burst * 4, s.rl_ip_refill_per_sec * 4)
    if not ok:
        raise _rate_limited(retry, "per IP")


def load_widget(db: Session, widget_id: str) -> Widget:
    w = widget_repo.get_public(db, widget_id)
    if w is None:
        raise APIError(404, "widget_not_found", "No active widget with this id.")
    return w


def check_origin(w: Widget, origin: str | None) -> None:
    if w.allowed_origins and (origin or "").lower() not in w.allowed_origins:
        raise APIError(403, "origin_not_allowed", "This widget does not accept submissions from this origin.")


def check_widget_limits(w: Widget, ip: str) -> None:
    s = get_settings()
    ok, retry = limiter.hit(f"ipw:{ip}:{w.id}", s.rl_ip_burst, s.rl_ip_refill_per_sec)
    if not ok:
        raise _rate_limited(retry, "per IP and widget")
    ok, retry = limiter.hit(f"w:{w.id}", s.rl_widget_burst, s.rl_widget_refill_per_sec)
    if not ok:
        raise _rate_limited(retry, "per widget")


def is_spam(payload: SubmissionIn) -> str | None:
    """Returns the reason if this looks like a bot, else None."""
    if payload.website:  # hidden honeypot field: no human can see it to fill it
        return "honeypot"
    if payload.elapsed_ms is not None and payload.elapsed_ms < get_settings().min_fill_ms:
        return "too_fast"
    return None


def validate_fields(w: Widget, values: dict[str, str]) -> dict[str, str]:
    """Check the visitor's values against this widget's own field rules. Collects every error, not just the first."""
    errors: list[dict] = []
    specs = {f["name"]: f for f in w.fields}
    for name in values:
        if name not in specs:
            errors.append({"field": f"fields.{name}", "message": "unknown field for this widget"})
    clean: dict[str, str] = {}
    for name, spec in specs.items():
        raw = values.get(name)
        value = (raw or "").strip()
        if not value:
            if spec.get("required"):
                errors.append({"field": f"fields.{name}", "message": "required"})
            continue
        if len(value) > spec.get("max_length", 200):
            errors.append({"field": f"fields.{name}", "message": f"longer than {spec['max_length']} characters"})
            continue
        if spec.get("type") == "email" and not EMAIL_RE.match(value):
            errors.append({"field": f"fields.{name}", "message": "not a valid email address"})
            continue
        if spec.get("type") == "tel" and not TEL_RE.match(value):
            errors.append({"field": f"fields.{name}", "message": "not a valid phone number"})
            continue
        clean[name] = value
    if errors:
        raise APIError(422, "validation_failed", "Some fields are invalid.", errors)
    return clean


def _geo_down(db: Session) -> set[str]:
    try:
        return {k[4:] for k, v in flag_repo.get_all(db).items() if k.startswith("geo_") and v == "down"}
    except Exception:  # flags are a dev tool; never let them break a submission
        log.exception("could not read runtime flags")
        return set()


def submit(db: Session, w: Widget, payload: SubmissionIn, meta: RequestMeta) -> SubmitResult:
    message = (w.display or {}).get("success_message") or "Thanks!"

    if meta.idempotency_key is not None and not IDEMPOTENCY_KEY_RE.match(meta.idempotency_key):
        raise APIError(400, "bad_idempotency_key", "Idempotency-Key must be 8-100 chars of A-Z a-z 0-9 _ -.")

    reason = is_spam(payload)
    if reason:
        widget_repo.increment_spam(db, w.id)
        db.commit()
        log.info("spam dropped widget=%s reason=%s", w.id, reason)
        # Same status and shape as a real success: the bot learns nothing.
        return SubmitResult(submission_id=str(uuid.uuid4()), message=message, dropped_as_spam=True)

    if meta.idempotency_key:
        existing = repo.get_by_idempotency_key(db, w.id, meta.idempotency_key)
        if existing:
            return SubmitResult(submission_id=existing.id, message=message, replayed=True)

    clean = validate_fields(w, payload.fields)

    geo = get_enricher().lookup(meta.ip, down=_geo_down(db))

    sub = Submission(
        id=str(uuid.uuid4()), widget_id=w.id, tenant_id=w.tenant_id, data=clean, ip_hash=hash_ip(meta.ip),
        country=geo.country if geo else None, country_code=geo.country_code if geo else None,
        city=geo.city if geo else None, geo_provider=geo.provider if geo else None,
        origin=(meta.origin or None) and meta.origin[:300], user_agent=(meta.user_agent or "")[:300] or None,
        idempotency_key=meta.idempotency_key,
    )
    repo.add(db, sub)
    db.flush()  # the job row below references the submission
    # Transactional outbox: the notification job is written in the same commit as the lead, so it is never lost,
    # and the actual email/webhook call happens later in the worker, so it can never fail this request.
    db.add(Job(kind="notify", submission_id=sub.id, tenant_id=w.tenant_id,
               max_attempts=get_settings().job_max_attempts))
    try:
        db.commit()
    except IntegrityError:
        # Two retries with the same Idempotency-Key raced; the other one won. Return its row.
        db.rollback()
        existing = meta.idempotency_key and repo.get_by_idempotency_key(db, w.id, meta.idempotency_key)
        if existing:
            return SubmitResult(submission_id=existing.id, message=message, replayed=True)
        raise
    log.info("submission stored id=%s widget=%s geo=%s", sub.id, w.id, sub.geo_provider or "none")
    return SubmitResult(submission_id=sub.id, message=message)
