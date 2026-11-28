from tests.conftest import make_tenant, make_widget, submit


def test_summary_counts_geo_and_per_widget(client):
    auth = make_tenant(client)
    w1 = make_widget(client, auth)
    w2 = make_widget(client, auth, title="Contact us", type="contact_form")
    for i in range(3):
        submit(client, w1["id"], ip=f"203.0.113.{i + 1}")
    submit(client, w2["id"], ip="203.0.113.50")
    submit(client, w2["id"], website="bot")  # spam

    s = client.get("/v1/dashboard/summary?days=7", headers=auth).json()
    assert s["total_submissions"] == 4
    assert s["unique_visitors"] == 4
    assert sum(d["count"] for d in s["by_day"]) == 4
    assert sum(c["count"] for c in s["by_country"]) == 4
    per = {x["widget_id"]: x for x in s["by_widget"]}
    assert per[w1["id"]]["submissions"] == 3
    assert per[w2["id"]]["submissions"] == 1 and per[w2["id"]]["spam_blocked"] == 1
    assert s["notification_jobs"] == {"pending": 4}

    only_w1 = client.get(f"/v1/dashboard/summary?widget_id={w1['id']}", headers=auth).json()
    assert only_w1["total_submissions"] == 3

    page = client.get("/v1/dashboard/submissions?limit=2", headers=auth).json()
    assert page["total"] == 4 and len(page["items"]) == 2


def test_dashboard_requires_auth_and_page_is_served(client):
    assert client.get("/v1/dashboard/summary").status_code == 401
    assert client.get("/v1/dashboard/submissions").status_code == 401
    r = client.get("/dashboard")
    assert r.status_code == 200 and "Lead-capture dashboard" in r.text


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"
