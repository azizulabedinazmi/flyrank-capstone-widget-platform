# EVIDENCE

One proof per Requirements checkbox (brief Section 6), plus the six acceptance probes (Section 13) and the shared
requirements. All output below is pasted from real runs on 2026-11-28 against the Docker Compose stack
(**PostgreSQL 16**, API + separate worker + Mailpit), produced by `scripts/probes.sh` and `pytest`.

> **Port note:** on the machine these were recorded on, another program already listened on `127.0.0.1:8000`, so
> the stack was started with `API_PORT=8800 PUBLIC_BASE_URL=http://localhost:8800 docker compose up -d` and probed
> with `BASE=http://localhost:8800 bash scripts/probes.sh`. Nothing else differs; the default is port 8000.

## Test suite (inside the API container)

```
$ docker compose exec api pytest -v
tests/test_dashboard.py::test_summary_counts_geo_and_per_widget PASSED
tests/test_dashboard.py::test_dashboard_requires_auth_and_page_is_served PASSED
tests/test_dashboard.py::test_health PASSED
tests/test_delivery.py::test_config_is_small_public_cached_and_etagged PASSED
tests/test_delivery.py::test_inactive_or_unknown_widget_config_is_404 PASSED
tests/test_delivery.py::test_versioned_bundle PASSED
tests/test_resilience.py::test_probe4_provider_a_down_then_b_answers PASSED
tests/test_resilience.py::test_probe4_all_providers_down_still_stored PASSED
tests/test_resilience.py::test_enricher_survives_exceptions_and_timeouts PASSED
tests/test_resilience.py::test_dev_controls_validation PASSED
tests/test_resilience.py::test_probe5_failing_side_effect_does_not_block_submission PASSED
tests/test_resilience.py::test_side_effect_succeeds_after_transient_failure PASSED
tests/test_submissions.py::test_cors_preflight PASSED
tests/test_submissions.py::test_probe1_valid_submission_stored_and_visible PASSED
tests/test_submissions.py::test_probe2_malformed_and_oversized_payloads PASSED
tests/test_submissions.py::test_field_errors_are_all_reported PASSED
tests/test_submissions.py::test_origin_allow_list PASSED
tests/test_submissions.py::test_probe3_burst_gets_429_and_service_keeps_serving PASSED
tests/test_submissions.py::test_probe3_same_ip_recovers_after_refill PASSED
tests/test_submissions.py::test_probe6_honeypot_is_silently_dropped PASSED
tests/test_submissions.py::test_too_fast_heuristic_blocks PASSED
tests/test_submissions.py::test_idempotency_key_replays_instead_of_duplicating PASSED
tests/test_widgets.py::test_requests_without_valid_auth_are_rejected PASSED
tests/test_widgets.py::test_full_crud PASSED
tests/test_widgets.py::test_widget_validation PASSED
tests/test_widgets.py::test_tenant_isolation PASSED
tests/test_widgets.py::test_embed_snippet PASSED
======================== 27 passed, 1 warning in 0.94s =========================
```

---

## Widget management

### ☑ Authenticated CRUD endpoints for widgets; requests without valid auth are rejected

Tests: `test_requests_without_valid_auth_are_rejected`, `test_full_crud`, `test_widget_validation`.

```
### Auth: no key / bad key are rejected
$ curl http://localhost:8800/v1/widgets
{"error":{"code":"unauthorized","message":"Missing or malformed API key. Send 'Authorization: Bearer lcp_...'."}}
-> HTTP 401
$ curl http://localhost:8800/v1/widgets -H 'Authorization: Bearer lcp_wrong'
{"error":{"code":"unauthorized","message":"Invalid API key."}}
-> HTTP 401

### CRUD: create, read, update, delete (tenant A)
POST   -> created wdg_d5e27121e82c
embed_snippet: <script src="http://localhost:8800/widget.js?id=wdg_d5e27121e82c" async></script>
GET    -> HTTP 200
PATCH  -> title: Renamed | config_version: 2
DELETE -> HTTP 204
GET after delete -> HTTP 404
```

### ☑ Multi-tenant isolation proven: tenant A cannot read or modify tenant B's widgets or submissions

Test: `test_tenant_isolation`, which also checks B's summary and submission list show zero of A's rows.

```
### Tenant isolation: tenant B tries tenant A's widget and data
B GET /v1/widgets/wdg_demo_signup -> HTTP 404
B PATCH /v1/widgets/wdg_demo_signup -> HTTP 404
B DELETE /v1/widgets/wdg_demo_signup -> HTTP 404
B GET /v1/dashboard/submissions?widget_id=wdg_demo_signup -> HTTP 404
B's own widget list: ['wdg_demo_globex']
A GET /v1/widgets/wdg_demo_signup -> HTTP 200 (still intact)
```

Enforced in the query, not the UI: e.g. `app/repositories/widgets.py` →
`select(Widget).where(Widget.id == widget_id, Widget.tenant_id == tenant_id)`.

### ☑ Embed snippet generated per widget

Test: `test_embed_snippet`. From the CRUD run above:

```
embed_snippet: <script src="http://localhost:8800/widget.js?id=wdg_d5e27121e82c" async></script>
```

---

## Widget delivery

### ☑ Public config endpoint serves a small payload with correct HTTP cache headers

Test: `test_config_is_small_public_cached_and_etagged` (asserts < 1 KB, no private fields, new ETag after PATCH).

```
### Delivery: config cache headers + ETag/304
$ curl -i http://localhost:8800/v1/public/widgets/wdg_demo_signup/config
HTTP/1.1 200 OK
cache-control: public, max-age=60, stale-while-revalidate=300
etag: W/"wdg_demo_signup-v1"
content-length: 471
access-control-allow-origin: *
If-None-Match: W/"wdg_demo_signup-v1" -> HTTP 304
```

### ☑ Widget JavaScript is served as a versioned bundle (new version = new URL)

Test: `test_versioned_bundle`. The version is the SHA-256 of the bundle file, so any change to `app/static/widget.js`
produces a new URL.

```
### Delivery: loader (short cache) -> content-hashed bundle (immutable)
HTTP/1.1 200 OK
cache-control: public, max-age=300
x-bundle-version: d49f8a328ee9
loader points at: /static/widget.d49f8a328ee9.js
HTTP/1.1 200 OK
cache-control: public, max-age=31536000, immutable
etag: "d49f8a328ee9"
```

### ☑ The widget renders on a page served from a different origin than the API

The customer site (`customer-site/index.html`, served by its own container on `:5500`) with both widgets
rendered by the API on another origin. The signup form shows the success message after a real browser
submission; the "Contact us" popover is open:

![customer site](docs/customer-site.jpg)

The browser's network log for that page load + submit. Because of the port note above, this run used a copy of
`customer-site/index.html` with the two snippets pointed at `:8800`, served on `http://localhost:5501`. The page
origin is `localhost:5501` and the API origin is `localhost:8800`:

```
GET     http://localhost:8800/widget.js?id=wdg_demo_signup                    → 200 OK
GET     http://localhost:8800/widget.js?id=wdg_demo_contact                   → 200 OK
GET     http://localhost:8800/static/widget.d49f8a328ee9.js                   → 200 OK
GET     http://localhost:8800/v1/public/widgets/wdg_demo_signup/config        → 200 OK
GET     http://localhost:8800/v1/public/widgets/wdg_demo_contact/config       → 200 OK
OPTIONS http://localhost:8800/v1/public/widgets/wdg_demo_signup/submissions   → 204 No Content
POST    http://localhost:8800/v1/public/widgets/wdg_demo_signup/submissions   → 201 Created
```

---

## Public submission API

### ☑ Cross-origin submissions work: CORS headers correct, preflight (OPTIONS) handled

Test: `test_cors_preflight` (also checks a disallowed method is refused and the admin API gets no CORS headers).

```
### CORS preflight
$ curl -i -X OPTIONS http://localhost:8800/v1/public/widgets/wdg_demo_signup/submissions -H 'Origin: http://localhost:5500' -H 'Access-Control-Request-Method: POST' -H 'Access-Control-Request-Headers: content-type, idempotency-key'
HTTP/1.1 204 No Content
access-control-allow-origin: *
access-control-expose-headers: Retry-After, Idempotent-Replayed, ETag
access-control-allow-methods: GET, POST, OPTIONS
access-control-allow-headers: Content-Type, Idempotency-Key
access-control-max-age: 600
```

### ☑ All incoming input validated; malformed and oversized payloads rejected with 4xx codes and JSON errors

Tests: `test_probe2_malformed_and_oversized_payloads` (12 cases: 400/404/413/415/422, none 500),
`test_field_errors_are_all_reported`, `test_origin_allow_list`.

```
### PROBE 2: malformed and oversized payloads -> clean 4xx JSON, never 500
$ malformed JSON
{"error":{"code":"malformed_json","message":"Request body is not valid JSON."}}
-> HTTP 400
$ fields is not an object
{"error":{"code":"validation_failed","message":"Request validation failed.","details":[{"field":"fields","message":"Input should be a valid dictionary","type":"dict_type"}]}}
-> HTTP 422
$ bad email + unknown field
{"error":{"code":"validation_failed","message":"Some fields are invalid.","details":[{"field":"fields.admin","message":"unknown field for this widget"},{"field":"fields.email","message":"not a valid email address"}]}}
-> HTTP 422
$ oversized body (20 KB)
{"error": {"code": "payload_too_large", "message": "Request body exceeds 16384 bytes."}}
-> HTTP 413
```

### ☑ Valid submissions stored safely, linked to the right widget and tenant

Test: `test_probe1_valid_submission_stored_and_visible` asserts `widget_id`, `tenant_id` (= the widget's tenant),
origin, geo, that the raw IP is not stored, and that exactly one notify job was queued in the same transaction.

```
### PROBE 1: valid cross-origin submission -> 2xx, stored, visible in dashboard API
{"id":"a9c4e79b-00f5-4224-a4c4-cc4d38b96204","status":"accepted","message":"You're in! Check your inbox."}
-> HTTP 201
dashboard latest: {"id": "a9c4e79b-00f5-4224-a4c4-cc4d38b96204", "data": {"email": "probe1-1795882662@example.com", "name": "Probe One"}, "country": "United States", "city": "Austin", "geo_provider": "mock_a", "origin": "http://localhost:5500"}
```

---

## Abuse protection

### ☑ Rate limiting per IP and/or per widget returns 429 under a burst, and the API keeps serving legitimate traffic

Tests: `test_probe3_burst_gets_429_and_service_keeps_serving`, `test_probe3_same_ip_recovers_after_refill`
(fake clock, deterministic).

```
### PROBE 3: burst of 20 parallel submissions from one IP -> 429s; normal traffic keeps working
status codes of the 20 requests:
      5 201
     15 429
$ the flooding IP is told when to come back
HTTP/1.1 429 Too Many Requests
retry-after: 1
$ a different visitor, right after the burst
{"id":"942fe300-cd8f-4c7d-a826-beb2f5155d87","status":"accepted","message":"You're in! Check your inbox."}
-> HTTP 201
$ the same IP at human pace (1.2 s later: one token refilled)
{"id":"b2b5315c-20d8-46e0-9ffd-807c5eb2363c","status":"accepted","message":"You're in! Check your inbox."}
-> HTTP 201
```

### ☑ At least one spam-prevention technique demonstrably blocks a spam submission

Tests: `test_probe6_honeypot_is_silently_dropped`, `test_too_fast_heuristic_blocks`.

```
### PROBE 6: honeypot filled like a bot -> silently dropped
before: total_submissions=52 spam_blocked=1
{"id":"6b57f19f-2646-44ff-bad6-af5529f5b4a7","status":"accepted","message":"You're in! Check your inbox."}
-> HTTP 201
after:  total_submissions=52 spam_blocked=2
```

API log line:

```
api-1  | 2026-11-28 16:18:05,154 INFO app.submissions spam dropped widget=wdg_demo_signup reason=honeypot
```

---

## Enrichment & safe side effects

### ☑ IP→geo enrichment uses a provider fallback chain: provider A down → provider B answers → submission enriched

Test: `test_probe4_provider_a_down_then_b_answers`.

```
### PROBE 4a: geo provider A down -> provider B enriches
{"providers":["mock_a","mock_b"],"flags":{"geo_mock_b":"up","notifier":"ok","geo_mock_a":"down"}}
{"id":"6d2f8bdb-12ac-436d-a928-fbdf8b687dd4","status":"accepted","message":"You're in! Check your inbox."}
-> HTTP 201
dashboard latest: {"id": "6d2f8bdb-12ac-436d-a928-fbdf8b687dd4", "data": {"email": "probe4a-1795882662@example.com"}, "country": "Germany", "city": "Berlin", "geo_provider": "mock_b", "origin": "http://localhost:5500"}
```

```
api-1  | 2026-11-28 16:17:53,064 WARNING app.geo geo provider mock_a is switched off, trying next
```

The real free providers used outside the proofs (`GEO_PROVIDERS=ip_api,ipapi_co`) were checked once by hand:

```
ip_api -> GeoResult(country='United States', country_code='US', city='Ashburn', provider='ip_api')
ipapi_co -> GeoResult(country='United States', country_code='US', city='Mountain View', provider='ipapi_co')
chain -> GeoResult(country='Australia', country_code='AU', city='South Brisbane', provider='ip_api')
private -> None      (192.168.1.5: both providers skip private IPs, chain returns no geo)
```

### ☑ All providers down → submission still succeeds (without geo)

Tests: `test_probe4_all_providers_down_still_stored`, `test_enricher_survives_exceptions_and_timeouts` (providers
that raise `TimeoutError` / `ProviderError`).

```
### PROBE 4b: both providers down -> stored anyway, without geo
{"providers":["mock_a","mock_b"],"flags":{"notifier":"ok","geo_mock_a":"down","geo_mock_b":"down"}}
{"id":"8185ae1c-d4ea-4243-a05b-0632fc2eb990","status":"accepted","message":"You're in! Check your inbox."}
-> HTTP 201
dashboard latest: {"id": "8185ae1c-d4ea-4243-a05b-0632fc2eb990", "data": {"email": "probe4b-1795882662@example.com"}, "country": null, "city": null, "geo_provider": null, "origin": "http://localhost:5500"}
```

```
api-1  | 2026-11-28 16:17:53,826 WARNING app.geo geo provider mock_a is switched off, trying next
api-1  | 2026-11-28 16:17:53,826 WARNING app.geo geo provider mock_b is switched off, trying next
api-1  | 2026-11-28 16:17:53,826 WARNING app.geo all geo providers failed; storing submission without geo
```

### ☑ A failing confirmation email / webhook does not prevent the submission from being stored

Tests: `test_probe5_failing_side_effect_does_not_block_submission`,
`test_side_effect_succeeds_after_transient_failure`.

```
### PROBE 5: email/webhook side effect forced to throw -> submission still 201 and stored
{"providers":["mock_a","mock_b"],"flags":{"geo_mock_a":"up","geo_mock_b":"up","notifier":"fail"}}
{"id":"c564f035-1423-4ae5-b4d2-e333bfd9fb4a","status":"accepted","message":"You're in! Check your inbox."}
-> HTTP 201
dashboard latest: {"id": "c564f035-1423-4ae5-b4d2-e333bfd9fb4a", "data": {"email": "probe5-1795882662@example.com"}, "country": "Bangladesh", "city": "Dhaka", "geo_provider": "mock_a", "origin": "http://localhost:5500"}
waiting for the worker's 3 attempts (backoff 2 s, 4 s)...
newest dead job:
[
    {
        "id": 28,
        "kind": "notify",
        "submission_id": "c564f035-1423-4ae5-b4d2-e333bfd9fb4a",
        "status": "dead",
        "attempts": 3,
        "max_attempts": 3,
        "next_run_at": "2026-11-28T16:18:01.200123+00:00",
        "last_error": "InjectedFailure: notifier switched to 'fail' via /v1/dev/faults"
    }
]
```

Worker log: retries with backoff, then the alert:

```
worker-1  | 2026-11-28 16:17:55,191 WARNING app.worker job 28 failed (attempt 1/3), retry in 2s: InjectedFailure: notifier switched to 'fail' via /v1/dev/faults
worker-1  | 2026-11-28 16:17:57,201 WARNING app.worker job 28 failed (attempt 2/3), retry in 4s: InjectedFailure: notifier switched to 'fail' via /v1/dev/faults
worker-1  | 2026-11-28 16:18:01,221 ERROR app.worker ALERT job 28 (notify) for submission c564f035-1423-4ae5-b4d2-e333bfd9fb4a is dead after 3 attempts: InjectedFailure: notifier switched to 'fail' via /v1/dev/faults
```

And when the notifier works, the email really arrives (Mailpit API, from the browser submission):

```
$ curl -s http://localhost:8025/api/v1/messages
owner@acme.test | New lead: Get 10% off your first bag | New submission on 'Get 10% off your first bag' from Austin, United States email: ...
```

---

## Documentation

### ☑ README with architecture diagram, setup instructions, API documentation; required files present

- [README.md](README.md): architecture diagram (ASCII), one-command setup + seed, full API reference, limitations
- [capstone.yaml](capstone.yaml): `run`, `seed`, `test`, `base_url`, endpoints, probes
- [EVIDENCE.md](EVIDENCE.md): this file
- [BUILDLOG.md](BUILDLOG.md): AI-usage log
- [.env.example](.env.example): every variable with placeholders
- [DESIGN.md](DESIGN.md): the phase-1 one-page design doc
- Interactive OpenAPI docs at `/docs`

---

## Shared requirements (Section 13)

| # | Requirement | Proof |
|---|---|---|
| 1 | Layered architecture | `app/routers` (HTTP) → `app/services` (logic) → `app/repositories` (SQL). Routers contain no SQL; services never see a `Request`. |
| 2 | Validation at the boundary | Probe 2 output above; `test_probe2_malformed_and_oversized_payloads` asserts no 500 across 12 bad inputs. |
| 3 | ≥1 background job with retries + failure alert | `app/worker.py`, a separate `worker` container: backoff retries → `dead` → `ALERT` log (+ optional `ALERT_WEBHOOK_URL`). Probe 5 log above. |
| 4 | Real persistence | Postgres 16; schema only via Alembic (`migrations/versions/0001_initial.py`: FKs, `ix_submissions_tenant_created`, `ix_submissions_widget_created`, `ix_jobs_status_next_run`, unique `(widget_id, idempotency_key)`, unique `(kind, submission_id)`). Tests run the same migrations. `alembic upgrade head` log: `Running upgrade  -> 0001, initial schema: tenants, widgets, submissions, jobs, runtime_flags` |
| 5 | Idempotency where it matters | `Idempotency-Key` → unique index; one notify job per submission. Output below. |
| 6 | Secrets clean | `.env` git-ignored, `.env.example` only placeholders; API keys stored as SHA-256; raw IPs never stored; `lcp_…` redacted from logs. Demo keys are local-only seed values. |
| 7 | Cost tracked, if AI used | Not applicable: no AI/LLM calls in the system. |

```
### Idempotency: same Idempotency-Key sent twice -> one row
{"id":"9d09160b-c754-4058-bf66-3166fe3c0ecf","status":"accepted","message":"You're in! Check your inbox."}
-> HTTP 201
idempotent-replayed: true
{"id":"9d09160b-c754-4058-bf66-3166fe3c0ecf","status":"accepted","message":"You're in! Check your inbox."}
-> HTTP 200
```

Dashboard summary after the run (aggregation queries):

```json
{"total_submissions": 53, "unique_visitors": 25, "by_country": [{"country_code": "DE", "country": "Germany", "count": 21}, {"country_code": "BD", "country": "Bangladesh", "count": 10}, {"country_code": "JP", "country": "Japan", "count": 10}, {"country_code": null, "country": "Unknown", "count": 6}, {"country_code": "US", "country": "United States", "count": 4}, {"country_code": "BR", "country": "Brazil", "count": 2}], "by_widget": [{"widget_id": "wdg_demo_signup", "title": "Get 10% off your first bag", "type": "signup_form", "submissions": 53, "spam_blocked": 2}, {"widget_id": "wdg_demo_contact", "title": "Questions about wholesale?", "type": "cta_popover", "submissions": 0, "spam_blocked": 0}], "notification_jobs": {"done": 26, "pending": 1, "dead": 2}}
```

![dashboard](docs/dashboard.jpg)
