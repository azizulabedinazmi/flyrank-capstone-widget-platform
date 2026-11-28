"""Probes 4 and 5: geo fallback chain and failing side effects."""

import logging

from app.db import SessionLocal
from app.models import Job, Submission
from app.services.geo import GeoEnricher, MockProvider, Provider, ProviderError
from app.worker import run_once
from tests.conftest import make_tenant, make_widget, submit


def faults(client, **values):
    r = client.post("/v1/dev/faults", json=values)
    assert r.status_code == 200, r.text
    return r.json()


def test_probe4_provider_a_down_then_b_answers(client, db):
    auth = make_tenant(client)
    w = make_widget(client, auth)

    r = submit(client, w["id"])
    assert db.get(Submission, r.json()["id"]).geo_provider == "mock_a"

    faults(client, geo_mock_a="down")
    r = submit(client, w["id"])
    assert r.status_code == 201
    row = db.get(Submission, r.json()["id"])
    assert row.geo_provider == "mock_b" and row.country is not None


def test_probe4_all_providers_down_still_stored(client, db):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    faults(client, geo_mock_a="down", geo_mock_b="down")
    r = submit(client, w["id"])
    assert r.status_code == 201
    row = db.get(Submission, r.json()["id"])
    assert row is not None and row.country is None and row.geo_provider is None

    faults(client, geo_mock_a="up", geo_mock_b="up")
    r = submit(client, w["id"], ip="203.0.113.99")
    assert db.get(Submission, r.json()["id"]).geo_provider == "mock_a"


def test_enricher_survives_exceptions_and_timeouts():
    class Exploding(Provider):
        name = "boom"

        def lookup(self, ip):
            raise TimeoutError("upstream hung")

    class Refusing(Provider):
        name = "nope"

        def lookup(self, ip):
            raise ProviderError("quota exceeded")

    assert GeoEnricher([Exploding(), Refusing()], 60).lookup("8.8.8.8") is None
    assert GeoEnricher([Exploding(), MockProvider("mock_b")], 60).lookup("8.8.8.8").provider == "mock_b"


def test_dev_controls_validation(client):
    assert client.post("/v1/dev/faults", json={"geo_mock_a": "sideways"}).status_code == 422
    assert client.post("/v1/dev/faults", json={"rm_rf": "down"}).status_code == 422


def test_probe5_failing_side_effect_does_not_block_submission(client, caplog):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    faults(client, notifier="fail")

    r = submit(client, w["id"])
    assert r.status_code == 201  # the request never waits on the email
    sub_id = r.json()["id"]

    with caplog.at_level(logging.WARNING):
        with SessionLocal() as s:
            for _ in range(3):  # backoff base is 0 in tests, so every retry is due immediately
                run_once(s)
    with SessionLocal() as s:
        job = s.query(Job).filter_by(submission_id=sub_id).one()
        assert job.status == "dead" and job.attempts == 3
        assert "InjectedFailure" in job.last_error
        assert s.get(Submission, sub_id) is not None  # lead is still there
    assert any("ALERT job" in m for m in caplog.messages)

    dead = client.get("/v1/dashboard/jobs?status=dead", headers=auth).json()
    assert [j["submission_id"] for j in dead] == [sub_id]


def test_side_effect_succeeds_after_transient_failure(client, caplog):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    faults(client, notifier="fail")
    sub_id = submit(client, w["id"]).json()["id"]
    with SessionLocal() as s:
        run_once(s)  # attempt 1 fails
    faults(client, notifier="ok")
    with caplog.at_level(logging.INFO):
        with SessionLocal() as s:
            run_once(s)  # attempt 2 succeeds
    with SessionLocal() as s:
        job = s.query(Job).filter_by(submission_id=sub_id).one()
        assert job.status == "done" and job.attempts == 2
    assert any("EMAIL (console) to=owner@acme.test" in m for m in caplog.messages)
