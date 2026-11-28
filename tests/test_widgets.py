from tests.conftest import SIGNUP_WIDGET, make_tenant, make_widget, submit


def test_requests_without_valid_auth_are_rejected(client):
    assert client.get("/v1/widgets").status_code == 401
    assert client.get("/v1/widgets", headers={"Authorization": "Bearer lcp_wrong"}).status_code == 401
    assert client.get("/v1/widgets", headers={"Authorization": "Basic abc"}).status_code == 401
    r = client.post("/v1/widgets", json=SIGNUP_WIDGET)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_full_crud(client):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    assert w["id"].startswith("wdg_") and w["config_version"] == 1

    assert client.get(f"/v1/widgets/{w['id']}", headers=auth).json()["title"] == "Join the newsletter"
    assert [x["id"] for x in client.get("/v1/widgets", headers=auth).json()] == [w["id"]]

    r = client.patch(f"/v1/widgets/{w['id']}", json={"title": "New title"}, headers=auth)
    assert r.status_code == 200 and r.json()["title"] == "New title" and r.json()["config_version"] == 2

    assert client.delete(f"/v1/widgets/{w['id']}", headers=auth).status_code == 204
    assert client.get(f"/v1/widgets/{w['id']}", headers=auth).status_code == 404


def test_widget_validation(client):
    auth = make_tenant(client)
    bad = [
        {**SIGNUP_WIDGET, "type": "carousel"},
        {**SIGNUP_WIDGET, "fields": []},
        {**SIGNUP_WIDGET, "fields": [SIGNUP_WIDGET["fields"][0]] * 2},  # duplicate names
        {**SIGNUP_WIDGET, "fields": [{"name": "website", "label": "x"}]},  # reserved honeypot name
        {**SIGNUP_WIDGET, "allowed_origins": ["not a url"]},
        {**SIGNUP_WIDGET, "unknown_key": 1},
    ]
    for body in bad:
        r = client.post("/v1/widgets", json=body, headers=auth)
        assert r.status_code == 422, body
        assert r.json()["error"]["code"] == "validation_failed"
    assert client.patch("/v1/widgets/wdg_x", json={}, headers=auth).status_code == 422


def test_tenant_isolation(client):
    a, b = make_tenant(client, "A"), make_tenant(client, "B")
    wa = make_widget(client, a)
    assert submit(client, wa["id"]).status_code == 201

    # B can't see, change, delete, embed or query stats for A's widget: 404, as if it didn't exist
    assert client.get(f"/v1/widgets/{wa['id']}", headers=b).status_code == 404
    assert client.patch(f"/v1/widgets/{wa['id']}", json={"title": "pwned"}, headers=b).status_code == 404
    assert client.delete(f"/v1/widgets/{wa['id']}", headers=b).status_code == 404
    assert client.get(f"/v1/widgets/{wa['id']}/embed", headers=b).status_code == 404
    assert client.get(f"/v1/dashboard/summary?widget_id={wa['id']}", headers=b).status_code == 404
    assert client.get(f"/v1/dashboard/submissions?widget_id={wa['id']}", headers=b).status_code == 404
    assert client.get("/v1/widgets", headers=b).json() == []
    assert client.get("/v1/dashboard/submissions", headers=b).json()["total"] == 0
    assert client.get("/v1/dashboard/summary", headers=b).json()["total_submissions"] == 0
    # ...and A still sees its own
    assert client.get("/v1/dashboard/submissions", headers=a).json()["total"] == 1
    assert client.get(f"/v1/widgets/{wa['id']}", headers=a).json()["title"] == "Join the newsletter"


def test_embed_snippet(client):
    auth = make_tenant(client)
    w = make_widget(client, auth)
    r = client.get(f"/v1/widgets/{w['id']}/embed", headers=auth)
    assert r.status_code == 200
    assert r.json()["snippet"] == f'<script src="http://api.test/widget.js?id={w["id"]}" async></script>'
    assert w["embed_snippet"] == r.json()["snippet"]
