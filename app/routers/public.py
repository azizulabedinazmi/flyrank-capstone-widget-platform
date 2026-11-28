"""Public, unauthenticated, called by browsers on websites we don't control. CORS is added by PublicCORSMiddleware."""

import json

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db import get_db
from app.errors import APIError, clean_pydantic_errors
from app.repositories import widgets as widget_repo
from app.schemas import SubmissionIn
from app.security import client_ip
from app.services import submissions as sub_svc
from app.services import widgets as widget_svc
from app.services.bundle import bundle

router = APIRouter(tags=["public (widget runtime)"])

WidgetId = Path(pattern=r"^[A-Za-z0-9_-]{1,40}$")

CONFIG_CACHE = "public, max-age=60, stale-while-revalidate=300"
LOADER_CACHE = "public, max-age=300"
BUNDLE_CACHE = "public, max-age=31536000, immutable"


@router.get("/widget.js", include_in_schema=True, summary="Loader script (the URL in the embed snippet)")
def loader(id: str = Query(default="", max_length=40)):
    # The loader is tiny and the same for every widget; it reads ?id= from its own <script src> at runtime.
    # It points at the content-hashed bundle, so shipping a new bundle = new URL = instant cache bust.
    return Response(bundle.loader_js, media_type="application/javascript",
                    headers={"Cache-Control": LOADER_CACHE, "X-Bundle-Version": bundle.version})


@router.get("/static/widget.{version}.js", summary="Versioned widget bundle (immutable)")
def widget_bundle(version: str):
    if version != bundle.version:
        # An old version was requested (e.g. a stale loader). Send the client to the current one, uncached.
        return Response(status_code=307, headers={"Location": bundle.path, "Cache-Control": "no-store"})
    return Response(bundle.js, media_type="application/javascript",
                    headers={"Cache-Control": BUNDLE_CACHE, "ETag": f'"{bundle.version}"'})


@router.get("/v1/public/widgets/{widget_id}/config", summary="Public widget config (cached, ETag)")
def widget_config(request: Request, widget_id: str = WidgetId, db: Session = Depends(get_db)):
    w = widget_repo.get_public(db, widget_id)
    if w is None:
        raise APIError(404, "widget_not_found", "No active widget with this id.", headers={"Cache-Control": "no-store"})
    etag = f'W/"{w.id}-v{w.config_version}"'
    headers = {"Cache-Control": CONFIG_CACHE, "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return JSONResponse(widget_svc.public_config(w), headers=headers)


@router.post("/v1/public/widgets/{widget_id}/submissions", status_code=201,
             summary="Submit a form (public, CORS, rate limited, spam filtered)")
async def submit(request: Request, widget_id: str = WidgetId, db: Session = Depends(get_db)):
    ip = client_ip(request)
    sub_svc.check_ip_limit(ip)

    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if ctype not in ("application/json", "text/plain"):
        raise APIError(415, "unsupported_media_type", "Send JSON (Content-Type: application/json).")
    raw = await request.body()
    try:
        parsed = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise APIError(400, "malformed_json", "Request body is not valid JSON.")
    if not isinstance(parsed, dict):
        raise APIError(400, "malformed_json", "Request body must be a JSON object.")
    try:
        payload = SubmissionIn.model_validate(parsed)
    except ValidationError as exc:
        raise APIError(422, "validation_failed", "Request validation failed.", clean_pydantic_errors(exc.errors()))

    meta = sub_svc.RequestMeta(
        ip=ip, origin=request.headers.get("origin"), user_agent=request.headers.get("user-agent"),
        idempotency_key=request.headers.get("idempotency-key"),
    )
    # The DB and geo calls below block; run them in the threadpool so the event loop stays free.
    def work():
        w = sub_svc.load_widget(db, widget_id)
        sub_svc.check_origin(w, meta.origin)
        sub_svc.check_widget_limits(w, ip)
        return sub_svc.submit(db, w, payload, meta)

    result = await run_in_threadpool(work)
    body = {"id": result.submission_id, "status": "accepted", "message": result.message}
    if result.replayed:
        return JSONResponse(body, status_code=200, headers={"Idempotent-Replayed": "true"})
    return JSONResponse(body, status_code=201)
