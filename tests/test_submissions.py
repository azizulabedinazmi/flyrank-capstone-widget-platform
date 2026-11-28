"""Probes 1, 2, 3 and 6, plus CORS and idempotency."""

from sqlalchemy import func, select

from app.models import Job, Submission, Widget
from tests.conftest import ORIGIN, make_tenant, make_widget, submit


def count(db, model=Submission):
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model))


def test_cors_preflight(client):
    r = client.options("/v1/public/widgets/wdg_any/submissions", headers={
        "Origin": ORIGIN, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type, idempotency-key"})
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == "*"
    assert "POST" in r.headers["access-control-allow-methods"]
    assert "Content-Type" in r.headers["access-control-allow-headers"]
    assert r.headers["access-control-max-age"] == "600"

    bad = client.options("/v1/public/widgets/wdg_any/submissions", headers={
        "Origin": ORIGIN, "Access-Control-Request-Method": "DELETE"})
    assert bad.status_code == 403

    # The admin API gets no CORS at all
    admin = client.options("/v1/widgets", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in admin.headers


def test_probe1_valid_submission_stored_and_visible(client, db):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    r = submit(client, w["id"])
    assert r.status_code == 201, r.text
    assert r.headers["access-control-allow-origin"] == "*"
    sub_id = r.json()["id"]

    row = db.get(Submission, sub_id)
    assert row.widget_id == w["id"] and row.data == {"email": "ada@example.com", "name": "Ada"}
    assert row.tenant_id == db.get(Widget, w["id"]).tenant_id
    assert row.origin == ORIGIN and row.country is not None and row.geo_provider == "mock_a"
    assert "203.0.113.7" not in row.ip_hash  # raw IP is never stored

    listed = client.get("/v1/dashboard/submissions", headers=auth).json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == sub_id
    assert count(db, Job) == 1  # notification queued in the same transaction


def test_probe2_malformed_and_oversized_payloads(client, db):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    url = f"/v1/public/widgets/{w['id']}/submissions"
    h = {"Origin": ORIGIN, "Content-Type": "application/json"}

    cases = [
        (client.post(url, content=b"{not json", headers=h), 400, "malformed_json"),
        (client.post(url, content=b"[1,2]", headers=h), 400, "malformed_json"),
        (client.post(url, content=b'{"fields": "nope"}', headers=h), 422, "validation_failed"),
        (client.post(url, content=b'{"fields": {}, "extra": 1}', headers=h), 422, "validation_failed"),
        (client.post(url, content=b"x" * 20_000, headers=h), 413, "payload_too_large"),
        (client.post(url, content=b"a=b", headers={**h, "Content-Type": "application/x-www-form-urlencoded"}),
         415, "unsupported_media_type"),
        (submit(client, w["id"], fields={"email": "not-an-email"}), 422, "validation_failed"),
        (submit(client, w["id"], fields={"name": "no email"}), 422, "validation_failed"),
        (submit(client, w["id"], fields={"email": "a@b.co", "hacker": "x"}), 422, "validation_failed"),
        (submit(client, w["id"], fields={"email": "a@b.co", "name": "x" * 81}), 422, "validation_failed"),
        (submit(client, "wdg_doesnotexist"), 404, "widget_not_found"),
        (submit(client, w["id"], headers={"Idempotency-Key": "bad key!"}), 400, "bad_idempotency_key"),
    ]
    for resp, status, code in cases:
        assert resp.status_code == status, (status, resp.text)
        assert resp.json()["error"]["code"] == code
        assert resp.headers["access-control-allow-origin"] == "*"  # browser can read the error
    assert count(db) == 0


def test_field_errors_are_all_reported(client):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    r = submit(client, w["id"], fields={"email": "bad", "name": "x" * 100, "zzz": "1"})
    fields = {d["field"] for d in r.json()["error"]["details"]}
    assert fields == {"fields.email", "fields.name", "fields.zzz"}


def test_origin_allow_list(client):
    auth = make_tenant(client)
    w = make_widget(client, auth, allowed_origins=["https://shop.example"])
    assert submit(client, w["id"]).status_code == 403
    r = submit(client, w["id"], headers={"Origin": "https://shop.example"})
    assert r.status_code == 201


def test_probe3_burst_gets_429_and_service_keeps_serving(client, db):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    statuses = [submit(client, w["id"], ip="198.51.100.9").status_code for _ in range(20)]
    assert statuses[:5] == [201] * 5
    assert statuses.count(429) == 15

    blocked = submit(client, w["id"], ip="198.51.100.9")
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1

    # Another visitor is unaffected, and the config endpoint still serves
    assert submit(client, w["id"], ip="198.51.100.10").status_code == 201
    assert client.get(f"/v1/public/widgets/{w['id']}/config").status_code == 200
    assert count(db) == 6


def test_probe3_same_ip_recovers_after_refill(client):
    from app.services import ratelimit

    auth = make_tenant(client)
    w = make_widget(client, auth)
    now = [1000.0]
    original = ratelimit.limiter._clock
    ratelimit.limiter._clock = lambda: now[0]
    try:
        codes = [submit(client, w["id"], ip="192.0.2.1").status_code for _ in range(8)]
        assert codes.count(429) == 3
        now[0] += 1.0  # one second later, at human pace
        assert submit(client, w["id"], ip="192.0.2.1").status_code == 201
    finally:
        ratelimit.limiter._clock = original


def test_probe6_honeypot_is_silently_dropped(client, db):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    r = submit(client, w["id"], website="http://spam.example")
    assert r.status_code == 201 and r.json()["status"] == "accepted"  # looks like success to the bot
    assert count(db) == 0
    db.expire_all()
    assert db.get(Widget, w["id"]).spam_blocked == 1


def test_too_fast_heuristic_blocks(client, db):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    assert submit(client, w["id"], elapsed_ms=200).status_code == 201
    assert count(db) == 0


def test_idempotency_key_replays_instead_of_duplicating(client, db):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    h = {"Idempotency-Key": "retry-abc-123"}
    first = submit(client, w["id"], headers=h)
    second = submit(client, w["id"], headers=h)
    assert first.status_code == 201
    assert second.status_code == 200 and second.headers["idempotent-replayed"] == "true"
    assert first.json()["id"] == second.json()["id"]
    assert count(db) == 1 and count(db, Job) == 1
