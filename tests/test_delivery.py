from app.services.bundle import bundle
from tests.conftest import ORIGIN, make_tenant, make_widget


def test_config_is_small_public_cached_and_etagged(client):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    r = client.get(f"/v1/public/widgets/{w['id']}/config", headers={"Origin": ORIGIN})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "public, max-age=60, stale-while-revalidate=300"
    assert r.headers["access-control-allow-origin"] == "*"
    assert len(r.content) < 1024
    body = r.json()
    assert "notify_email" not in body and "tenant_id" not in body and "webhook_url" not in body

    etag = r.headers["etag"]
    r2 = client.get(f"/v1/public/widgets/{w['id']}/config", headers={"If-None-Match": etag})
    assert r2.status_code == 304

    client.patch(f"/v1/widgets/{w['id']}", json={"title": "Changed"}, headers=auth)
    r3 = client.get(f"/v1/public/widgets/{w['id']}/config", headers={"If-None-Match": etag})
    assert r3.status_code == 200 and r3.headers["etag"] != etag


def test_inactive_or_unknown_widget_config_is_404(client):
    auth = make_tenant(client)
    w = make_widget(client, auth, active=False)
    assert client.get(f"/v1/public/widgets/{w['id']}/config").status_code == 404
    assert client.get("/v1/public/widgets/wdg_nope/config").status_code == 404


def test_versioned_bundle(client):
    loader = client.get("/widget.js?id=wdg_x")
    assert loader.status_code == 200
    assert loader.headers["cache-control"] == "public, max-age=300"
    assert f"/static/widget.{bundle.version}.js" in loader.text

    b = client.get(f"/static/widget.{bundle.version}.js")
    assert b.status_code == 200
    assert b.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert b.headers["content-type"].startswith("application/javascript")

    old = client.get("/static/widget.000000000000.js", follow_redirects=False)
    assert old.status_code == 307 and old.headers["location"] == bundle.path
