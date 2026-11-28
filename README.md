<a name="readme-top"></a>

[![LinkedIn](https://custom-icon-badges.demolab.com/badge/LinkedIn-0A66C2?logo=linkedin-white&logoColor=fff)](https://www.linkedin.com/in/azizulabedin/)
[![GitHub](https://img.shields.io/badge/GitHub-181717?logo=github&logoColor=white)](https://github.com/azizulabedinazmi)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Docker](https://img.shields.io/badge/Docker_Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![Tests](https://img.shields.io/badge/tests-27_passing-1A7A4A)](#tests)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

<div align="center">
  <h3>Embeddable Widget & Lead-Capture Platform</h3>
  <p>
    A customer defines a widget, pastes <b>one line of <code>&lt;script&gt;</code></b> into any website, and the
    platform safely catches what the public internet sends back: validated, rate limited, spam filtered,
    geo-enriched with a fallback chain, stored per tenant, and shown on a dashboard.
    <br /><br />
    FlyRank AI Internship · Backend AI Engineering · Week 8 Capstone · Python lane (FastAPI + Postgres)
  </p>
</div>

<p align="center"><img src="docs/customer-site.jpg" alt="A demo customer website on another origin with the injected signup form showing a success message and the open Contact us popover." width="820"></p>

<details>
  <summary>Table of Contents</summary>
  <ol>
    <li><a href="#what">What it does</a></li>
    <li><a href="#run">Run it (one command)</a></li>
    <li><a href="#arch">Architecture</a></li>
    <li><a href="#api">API reference</a></li>
    <li><a href="#embed">The embed flow</a></li>
    <li><a href="#hardening">How the public endpoint is hardened</a></li>
    <li><a href="#probes">Acceptance probes</a></li>
    <li><a href="#tests">Tests</a></li>
    <li><a href="#config">Configuration</a></li>
    <li><a href="#limits">Limitations (honest)</a></li>
    <li><a href="#structure">Repository structure</a></li>
  </ol>
</details>

## 🧭 What it does <a name="what"></a>

| Actor | Path | Concern it teaches |
|---|---|---|
| **Widget owner** (API key) | CRUD widgets, get the embed snippet, read dashboard stats | multi-tenant auth, tenant isolation, aggregation queries |
| **Customer website** (any origin) | `<script src=".../widget.js?id=...">` → loader → hashed bundle → config | HTTP caching, versioned assets |
| **Website visitor** (anyone) | `OPTIONS` + `POST /v1/public/widgets/{id}/submissions` | CORS, boundary validation, rate limiting, spam, fallback chains, safe side effects |

Three widget types: `signup_form`, `contact_form`, `cta_popover` (a floating button that opens the form).

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## 🚀 Run it (one command) <a name="run"></a>

Needs Docker (Docker Desktop on Windows/macOS). No accounts, no keys, no credit card.

```bash
git clone https://github.com/azizulabedinazmi/flyrank-capstone-widget-platform.git
cd flyrank-capstone-widget-platform
docker compose up --build -d
```

On start the API runs the Alembic migrations and seeds demo data (two tenants, three widgets, 24 past
submissions). Then open:

| URL | What |
|---|---|
| http://localhost:5500 | **Customer site**: a second origin with the widgets embedded. Submit the form. |
| http://localhost:8000/dashboard | Dashboard table. Paste the demo key `lcp_demo_acme_local_only_key` |
| http://localhost:8000/docs | Interactive OpenAPI docs for every endpoint |
| http://localhost:8025 | Mailpit inbox: the "New lead" notification emails |

```bash
docker compose exec api python -m scripts.seed   # re-run the seed (idempotent)
docker compose exec api pytest -q                # 27 tests
bash scripts/probes.sh                           # all six acceptance probes with curl against the live stack
docker compose down -v                           # stop and wipe the database
```

> **Port 8000 already in use?** Run `API_PORT=8800 PUBLIC_BASE_URL=http://localhost:8800 docker compose up -d` and
> `BASE=http://localhost:8800 bash scripts/probes.sh`. (The customer page's snippets point at `:8000`; edit the two
> `<script>` lines in `customer-site/index.html` to match.)

**Without Docker** (SQLite, worker in-process):

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env    # then set DATABASE_URL=sqlite:///./widget_platform.db and SMTP_HOST= (empty)
alembic upgrade head && python -m scripts.seed
RUN_WORKER_INPROCESS=true uvicorn app.main:app --port 8000
python -m http.server 5500 --directory customer-site   # second origin, in another terminal
```

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## 🏗️ Architecture <a name="arch"></a>

```
 Widget owner ──Bearer lcp_...──►  /v1/widgets (CRUD, embed)  ─┐
              ◄──────────────────  /v1/dashboard/*            ─┤
                                                                │       ┌──────────────────────────┐
 Customer site (any origin)                                     ├──────►│ PostgreSQL               │
   <script src="/widget.js?id=wdg_…">                           │       │  tenants  widgets        │
     │ GET /widget.js              max-age=300 (tiny loader)    │       │  submissions (tenant_id) │
     │ GET /static/widget.<hash>.js  max-age=1y, immutable      │       │  jobs (outbox)           │
     │ GET /v1/public/widgets/{id}/config  max-age=60 + ETag    │       │  runtime_flags (dev)     │
     ▼ render form (Shadow DOM)                                 │       └──────────▲───────────────┘
 Visitor                                                        │                  │ poll due jobs
   │ OPTIONS (preflight) ─► 204 + CORS headers                  │       ┌──────────┴───────────────┐
   │ POST /v1/public/widgets/{id}/submissions                   │       │ worker (python -m        │
   │   ├ body > 16 KB ............................ 413          │       │   app.worker)            │
   │   ├ per-IP token bucket ...................... 429          │       │ email (Mailpit/SMTP)     │
   │   ├ not JSON / wrong shape ................... 400 / 422    │       │ webhook                  │
   │   ├ unknown widget / origin not allowed ...... 404 / 403    │       │ retry 2s, 4s → dead      │
   │   ├ per-IP+widget and per-widget buckets ..... 429          │       │ → ALERT (log + webhook)  │
   │   ├ honeypot / too fast ...... 201 look-alike, dropped      │       └──────────────────────────┘
   │   ├ Idempotency-Key seen ..... 200 replay of first row      │
   │   ├ per-widget field rules ................... 422          │
   │   ├ geo: mock_a/ip_api ─fail─► mock_b/ipapi_co ─fail─► none │
   │   └ INSERT submission + INSERT notify job (one transaction)─┘
   ◄── 201 {"id", "status": "accepted", "message"}
```

**Layers** (requirement: data / logic / HTTP separated):

| Layer | Folder | Rule |
|---|---|---|
| HTTP | `app/routers/`, `app/middleware.py` | parses requests, shapes responses, no SQL |
| Logic | `app/services/` | rules, rate limits, geo chain, notifier; never sees a `Request` |
| Data | `app/repositories/`, `app/models.py`, `migrations/` | all SQL; every tenant query takes `tenant_id` |

The full one-page design (data model, indexes, decisions, the explicit non-goal) is in [DESIGN.md](DESIGN.md).

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## 📚 API reference <a name="api"></a>

All errors share one shape: `{"error": {"code": "...", "message": "...", "details": [...]}}`. Full schemas live
at `/docs`.

### Widget management (needs `Authorization: Bearer lcp_...`)

| Method & path | Body / query | Success | Errors |
|---|---|---|---|
| `POST /v1/tenants` | `{"name"}` | `201 {tenant_id, api_key}`: key shown once | 422, 429 |
| `GET /v1/me` | | `200 {tenant_id, name}` | 401 |
| `POST /v1/widgets` | `{type, title, description?, fields[], button_text?, display?, allowed_origins?, notify_email?, webhook_url?, active?}` | `201` widget + `embed_snippet` | 401, 422 |
| `GET /v1/widgets` | | `200 [widget]` (own only) | 401 |
| `GET /v1/widgets/{id}` | | `200` | 401, 404 (incl. other tenant's) |
| `PATCH /v1/widgets/{id}` | any subset of the create fields | `200`, `config_version` +1 | 401, 404, 422 |
| `DELETE /v1/widgets/{id}` | | `204` | 401, 404 |
| `GET /v1/widgets/{id}/embed` | | `200 {snippet, script_url}` | 401, 404 |

A field is `{"name": "email", "label": "Email", "type": "text|email|textarea|tel", "required": true, "max_length": 254}`.

```bash
curl -X POST http://localhost:8000/v1/widgets -H "Authorization: Bearer lcp_demo_acme_local_only_key" \
  -H "Content-Type: application/json" -d '{"type":"signup_form","title":"Join us",
  "fields":[{"name":"email","label":"Email","type":"email","required":true}]}'
# -> 201 {..., "id":"wdg_3f9c…", "embed_snippet":"<script src=\"http://localhost:8000/widget.js?id=wdg_3f9c…\" async></script>"}
```

### Public (no auth, CORS `*`)

| Method & path | Cache-Control | Notes |
|---|---|---|
| `GET /widget.js?id=…` | `public, max-age=300` | ~600-byte loader; points at the current bundle hash |
| `GET /static/widget.{hash}.js` | `public, max-age=31536000, immutable` | old hash → `307` to current, `no-store` |
| `GET /v1/public/widgets/{id}/config` | `public, max-age=60, stale-while-revalidate=300` | `ETag` / `304`; no emails, webhooks or tenant ids |
| `OPTIONS /v1/public/widgets/{id}/submissions` | `Access-Control-Max-Age: 600` | `204`; allows `POST` + `Content-Type, Idempotency-Key` |
| `POST /v1/public/widgets/{id}/submissions` | | see below |

```bash
curl -X POST http://localhost:8000/v1/public/widgets/wdg_demo_signup/submissions \
  -H "Origin: http://localhost:5500" -H "Content-Type: application/json" -H "Idempotency-Key: 7f1c2a9e-demo" \
  -d '{"fields":{"email":"ada@example.com","name":"Ada"},"website":"","elapsed_ms":4200}'
# -> 201 {"id":"…","status":"accepted","message":"You're in! Check your inbox."}
```

| Status | When |
|---|---|
| `201` | stored (or dropped as spam; deliberately identical) |
| `200` + `Idempotent-Replayed: true` | same `Idempotency-Key` already stored: returns the original id |
| `400` | not JSON, not an object, bad `Idempotency-Key` |
| `403` | widget has `allowed_origins` and this `Origin` isn't one |
| `404` | unknown or inactive widget |
| `413` | body over 16 KB (checked on `Content-Length` *and* on streamed bytes) |
| `415` | not `application/json` / `text/plain` |
| `422` | schema or per-widget field rule broken: every bad field listed in `details` |
| `429` + `Retry-After` | rate limited |

### Dashboard (needs `Authorization: Bearer lcp_...`)

| Method & path | Returns |
|---|---|
| `GET /v1/dashboard/summary?days=30&widget_id=` | totals, unique visitors, `by_day`, `by_country`, `by_widget` (leads + spam blocked), notification job health |
| `GET /v1/dashboard/submissions?widget_id=&limit=&offset=` | paginated submissions with geo |
| `GET /v1/dashboard/jobs?status=dead` | background notification jobs, attempts, last error |
| `GET /dashboard` | the HTML table page (key stays in `sessionStorage`) |

<p align="center"><img src="docs/dashboard.jpg" alt="Dashboard: submission count, unique visitors, spam blocked, notifications sent and dead, then tables per widget, by country, by day, and the latest submissions with location, geo provider and origin." width="820"></p>

### Dev controls (only with `DEV_CONTROLS=true`, only from loopback/private IPs)

| Method & path | Body |
|---|---|
| `GET/POST /v1/dev/faults` | `{"geo_mock_a": "down"}`, `{"geo_mock_b": "up"}`, `{"notifier": "fail"}` … |
| `POST /v1/dev/reset-rate-limits` | |

Switches live in the `runtime_flags` table, so the API and the separate worker process see the same state.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## 🔌 The embed flow <a name="embed"></a>

1. Owner creates a widget → response includes `embed_snippet`.
2. The customer pastes `<script src="http://localhost:8000/widget.js?id=wdg_…" async></script>` anywhere.
3. The **loader** reads `?id=` from its own `src` (`document.currentScript`), inserts a mount `<div>` right after
   itself, queues the id, and adds the **bundle** `<script>` once per page, even with several widgets.
4. The bundle fetches the **config**, renders the form into a **Shadow DOM** (page CSS can't break it, and it
   can't break the page), and writes all text with `textContent` (no HTML injection from config).
5. On submit it sends the fields, the hidden honeypot `website`, `elapsed_ms` and an `Idempotency-Key` (a new UUID
   per lead). On a network error it retries once with the **same** key, so the lead is stored at most once.

Release a new bundle → its content hash changes → the loader (5 min cache) points at a new URL → every browser
fetches it once and caches it for a year.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## 🛡️ How the public endpoint is hardened <a name="hardening"></a>

| Threat | Defence | Where |
|---|---|---|
| Huge bodies / slowloris-style chunked uploads | 16 KB cap on `Content-Length` and on streamed bytes → `413` | `app/middleware.py` |
| Junk JSON, wrong types, extra keys | Pydantic `extra="forbid"` envelope, then each widget's own field rules (required, max length, email/tel format, unknown fields) → `400`/`422`, never `500` | `app/schemas.py`, `services/submissions.py` |
| Floods | token buckets: per IP (burst 20, 4/s) before any DB work; per IP+widget (burst 5, 1/s); per widget (burst 100, 20/s) → `429` + `Retry-After` | `services/ratelimit.py` |
| Bots | hidden honeypot field + "filled in < 1.5 s" check; bots get a fake `201`, nothing is stored, `spam_blocked` +1 | `services/submissions.py` |
| Duplicate leads from retries | `Idempotency-Key` + unique index `(widget_id, idempotency_key)`; a race is caught via `IntegrityError` | `services/submissions.py` |
| Geo API outage / quota | chain A → B → none, 2 s timeout each, per-IP cache, every exception swallowed and logged | `services/geo.py` |
| SMTP / webhook outage | transactional outbox: the request only inserts a job; the worker retries (2 s, 4 s) then marks it `dead` + `ALERT` | `app/worker.py` |
| Embedding on unauthorised sites | optional per-widget `allowed_origins` → `403` | `services/submissions.py` |
| Cross-tenant access | every query filters by `tenant_id`; another tenant's id → `404` (no existence leak) | `app/repositories/` |
| Leaked secrets | API keys stored as SHA-256 only; raw IPs never stored (salted hash); `lcp_…` redacted from logs; `.env` git-ignored | `app/security.py`, `app/main.py` |
| SSRF via webhook URL | resolved address must be public (switch off only for local demos) | `services/notifier.py` |
| Admin API from a browser on another site | CORS headers only on public paths; admin API gets none | `app/middleware.py` |

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## ✅ Acceptance probes <a name="probes"></a>

`bash scripts/probes.sh` runs every one against the live stack. The pasted output is in [EVIDENCE.md](EVIDENCE.md).

| Probe | How to trigger | Result |
|---|---|---|
| 1 | valid POST from `Origin: http://localhost:5500` (or just use the customer site) | `201`, row visible in `/v1/dashboard/submissions` |
| 2 | malformed JSON / wrong shape / bad fields / 20 KB body | `400` / `422` / `422` / `413`, JSON errors |
| 3 | 20 parallel POSTs from one IP | 5 × `201`, 15 × `429`; other visitor `201`; same IP 1 s later `201` |
| 4 | `POST /v1/dev/faults {"geo_mock_a":"down"}` then also `geo_mock_b` | `geo_provider: mock_b`; then stored with `country: null` |
| 5 | `POST /v1/dev/faults {"notifier":"fail"}` | `201` and stored; job `dead` after 3 attempts, `ALERT` in worker log |
| 6 | send `"website": "http://spam…"` | `201` look-alike, row count unchanged, `spam_blocked` +1 |

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## 🧪 Tests <a name="tests"></a>

27 deterministic pytest tests (`tests/`), run against the **real Alembic migrations** on SQLite, with mock geo
providers and a fake clock for the rate limiter:

```
tests/test_widgets.py      auth 401, CRUD, validation, tenant isolation, embed snippet
tests/test_delivery.py     cache headers, ETag/304, versioned bundle, 404 for inactive widgets
tests/test_submissions.py  CORS preflight, probes 1/2/3/6, origin allow-list, idempotency, too-fast heuristic
tests/test_resilience.py   probe 4 (A down → B, both down), probe 5 (dead job + ALERT), recovery after failure
tests/test_dashboard.py    summary aggregates, pagination, auth, health
```

```bash
docker compose exec api pytest -q      # or locally: pip install -r requirements-dev.txt && pytest -q
```

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## ⚙️ Configuration <a name="config"></a>

Everything is an environment variable; [.env.example](.env.example) lists all of them with safe placeholders.
Compose has local-demo defaults for each, so no `.env` is needed to start. The important ones:

| Variable | Default (compose) | Meaning |
|---|---|---|
| `GEO_PROVIDERS` | `mock_a,mock_b` | fallback chain. Use `ip_api,ipapi_co` for the real free APIs |
| `TRUST_PROXY_HEADERS` | `true` | read the visitor IP from `X-Forwarded-For` (demo only; lets curl fake visitors) |
| `DEV_CONTROLS` | `true` | enables `/v1/dev/*` fault switches. **false in production** |
| `RL_IP_BURST` / `RL_IP_REFILL_PER_SEC` | `5` / `1` | per IP+widget bucket |
| `MAX_SUBMISSION_BYTES` | `16384` | public body cap |
| `SMTP_HOST` | `mailpit` | empty → emails are printed to the worker log |
| `ALERT_WEBHOOK_URL` | empty | dead jobs are also POSTed here (e.g. a Slack incoming webhook) |
| `API_PORT` | `8000` | host port for the API |

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## ⚠️ Limitations (honest) <a name="limits"></a>

- **Rate limits are in memory, one process.** Several API replicas would each have their own buckets; Redis (or a
  Postgres table) is the upgrade. Restarting the API resets them.
- **`TRUST_PROXY_HEADERS=true` is a demo setting.** It lets anyone pick their own IP for rate limiting. Behind a
  real proxy it must be set to trust only that proxy.
- **The honeypot and timing check stop naive bots only.** A headless browser that renders the form gets through.
  CAPTCHA or proof-of-work (a stretch goal) is not built.
- **CORS is `*` on public paths.** Origin restriction is opt-in per widget (`allowed_origins`), and the `Origin`
  header can be spoofed by non-browser clients. It stops embedding, not determined scripts.
- **Notifications are at-least-once.** If the email succeeds and the webhook then fails, the retry sends the email
  again.
- **The geo cache is per process and in memory**, and dev fault switches only clear it in the API process.
- **The dashboard is deliberately minimal**: one read-only page, no charts. There is no UI to create widgets; that
  is the explicit non-goal in DESIGN.md.
- **No AI/LLM calls are made**, so shared requirement #7 (cost tracking) does not apply.

<p align="right">(<a href="#readme-top">back to top</a>)</p>

## 🗂️ Repository structure <a name="structure"></a>

```
app/
  main.py               app factory, middleware order, /health, /dashboard
  config.py             env-based settings
  db.py  models.py      engine/session, ORM models
  middleware.py         body-size cap + public CORS (pure ASGI)
  errors.py  security.py  schemas.py
  routers/              HTTP: account, widgets, public, dashboard, dev
  services/             logic: widgets, submissions, ratelimit, geo, notifier, stats, bundle
  repositories/         data: tenants, widgets, submissions, jobs, flags
  static/widget.js      the browser bundle (served as widget.<hash>.js)
  static/dashboard.html the dashboard table page
  worker.py             background job runner
migrations/             Alembic (0001_initial: tables, indexes, unique constraints)
scripts/                seed.py, probes.sh, entrypoint.sh
customer-site/          the second-origin demo page
tests/                  pytest suite
DESIGN.md  EVIDENCE.md  BUILDLOG.md  capstone.yaml  .env.example  docker-compose.yml  Dockerfile
```

<p align="right">(<a href="#readme-top">back to top</a>)</p>
