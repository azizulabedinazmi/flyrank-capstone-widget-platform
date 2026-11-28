import logging
import re
import threading
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import errors
from app.config import get_settings
from app.db import get_db
from app.middleware import BodySizeLimitMiddleware, PublicCORSMiddleware
from app.routers import account, dashboard, dev, public, widgets
from app.services.bundle import STATIC, bundle


class _RedactAuth(logging.Filter):
    """Belt and braces: never let a bearer key reach the logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if "lcp_" in msg:
            record.msg = re.sub(r"lcp_[A-Za-z0-9_\-]+", "lcp_***", msg)
            record.args = ()
        return True


def _setup_logging() -> None:
    logging.basicConfig(level=get_settings().log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for h in logging.getLogger().handlers:
        h.addFilter(_RedactAuth())


@asynccontextmanager
async def lifespan(_: FastAPI):
    _setup_logging()
    logging.getLogger("app").info("widget bundle version %s", bundle.version)
    stop = threading.Event()
    if get_settings().run_worker_inprocess:
        from app.worker import loop
        threading.Thread(target=loop, args=(stop,), daemon=True, name="worker").start()
    yield
    stop.set()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Embeddable Widget & Lead-Capture Platform",
        version="1.0.0",
        description=(
            "Owners manage widgets with an API key (`Authorization: Bearer lcp_...`). Websites load "
            "`/widget.js?id=...`. Visitors POST to the public, CORS-enabled, rate-limited submission endpoint."
        ),
        lifespan=lifespan,
    )
    errors.install(app)
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(PublicCORSMiddleware)  # added last = outermost, so even 413s get CORS headers

    for r in (account.router, widgets.router, public.router, dashboard.router, dev.router):
        app.include_router(r)

    @app.get("/health", tags=["ops"])
    def health(db: Session = Depends(get_db)):
        db.execute(text("SELECT 1"))
        return {"status": "ok", "bundle_version": bundle.version}

    @app.get("/dashboard", include_in_schema=False)
    def dashboard_page():
        return FileResponse(STATIC / "dashboard.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
