import os
import tempfile

# Configure BEFORE the app is imported: settings are read once.
_tmp = tempfile.mkdtemp()
os.environ.update({
    "DATABASE_URL": f"sqlite:///{_tmp}/test.db",
    "GEO_PROVIDERS": "mock_a,mock_b",
    "DEV_CONTROLS": "true",
    "TRUST_PROXY_HEADERS": "true",
    "RUN_WORKER_INPROCESS": "false",
    "SMTP_HOST": "",
    "JOB_BACKOFF_BASE_SEC": "0",
    "PUBLIC_BASE_URL": "http://api.test",
})

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.geo import get_enricher  # noqa: E402
from app.services.ratelimit import limiter  # noqa: E402

ORIGIN = "http://localhost:5500"


@pytest.fixture(scope="session", autouse=True)
def migrated():
    cfg = Config("alembic.ini")
    cfg.attributes["url"] = os.environ["DATABASE_URL"]
    command.upgrade(cfg, "head")  # the real migrations, not create_all
    yield


@pytest.fixture(autouse=True)
def clean_state():
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
    limiter.reset()
    get_enricher().clear_cache()
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db():
    with SessionLocal() as s:
        yield s


def make_tenant(client, name="Acme"):
    r = client.post("/v1/tenants", json={"name": name})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['api_key']}"}


SIGNUP_WIDGET = {
    "type": "signup_form",
    "title": "Join the newsletter",
    "fields": [
        {"name": "email", "label": "Email", "type": "email", "required": True, "max_length": 254},
        {"name": "name", "label": "Name", "type": "text", "required": False, "max_length": 80},
    ],
    "button_text": "Sign up",
    "notify_email": "owner@acme.test",
}


def make_widget(client, auth, **overrides):
    r = client.post("/v1/widgets", json={**SIGNUP_WIDGET, **overrides}, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()


def submit(client, widget_id, fields=None, ip="203.0.113.7", **extra):
    headers = {"Origin": ORIGIN, "X-Forwarded-For": ip, **extra.pop("headers", {})}
    body = {"fields": fields if fields is not None else {"email": "ada@example.com", "name": "Ada"},
            "elapsed_ms": 4000, **extra}
    return client.post(f"/v1/public/widgets/{widget_id}/submissions", json=body, headers=headers)
