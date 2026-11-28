# Design: Embeddable Widget & Lead-Capture Platform

One page. Written before the code; small edits after are noted at the bottom.

## Problem

A customer (tenant) defines a widget (a signup form, contact form or call-to-action popover), pastes one
`<script>` line into any website, and receives the submissions. The submission endpoint is public: browsers we
don't control send it data from origins we can't predict. So it has to validate everything, survive floods and
bots, keep working when third-party geo APIs are down, and never lose a lead because an email failed.

## Three request paths

```
1. Owner (authenticated, Bearer API key)
   POST/GET/PATCH/DELETE /v1/widgets[/{id}]   -> widgets table, always filtered by tenant_id
   GET /v1/widgets/{id}/embed                  -> one-line <script> snippet
   GET /v1/dashboard/summary | /submissions    -> aggregates over submissions, filtered by tenant_id

2. Customer website (public, cached, CORS *)
   GET /widget.js?id=...            loader, Cache-Control: max-age=300 (small, may change)
     -> GET /static/widget.<hash>.js  bundle, max-age=31536000, immutable (content hash in URL = cache bust)
     -> GET /v1/public/widgets/{id}/config  max-age=60 + ETag (304 on match)

3. Visitor (public, CORS, protected)
   OPTIONS + POST /v1/public/widgets/{id}/submissions
     size cap (413) -> JSON parse (400) -> schema + per-widget field rules (422)
     -> origin allow-list (403) -> rate limit per IP+widget and per widget (429 + Retry-After)
     -> honeypot / timing heuristic (silently dropped, 202 like success)
     -> idempotency key replay (200, same submission)
     -> geo: provider A -> provider B -> none   (never fails the request)
     -> INSERT submission + INSERT notify job   (one transaction: transactional outbox)
     -> 201
   worker (separate process): picks due jobs -> email/webhook -> retry with backoff -> dead + ALERT
```

## Data model (Postgres, Alembic migrations)

| Table | Key columns | Indexes / constraints |
|---|---|---|
| `tenants` | id, name, api_key_hash (sha256), created_at | unique(api_key_hash) |
| `widgets` | id (public, `wdg_...`), tenant_id, type, title, description, fields (JSON), button_text, display (JSON), allowed_origins (JSON), notify_email, webhook_url, active, config_version, spam_blocked, timestamps | index(tenant_id) |
| `submissions` | id (uuid), widget_id, tenant_id, data (JSON), ip_hash, country, country_code, city, geo_provider, origin, user_agent, idempotency_key, created_at | index(tenant_id, created_at), index(widget_id, created_at), unique(widget_id, idempotency_key) |
| `jobs` | id, kind, submission_id, payload, status, attempts, max_attempts, next_run_at, last_error, timestamps | index(status, next_run_at), unique(kind, submission_id) |
| `runtime_flags` | key, value | fault-injection switches shared by api + worker (dev only) |

`tenant_id` is stored on submissions too, so every dashboard query filters by tenant without a join. Raw IPs are
never stored: only a salted SHA-256 (`ip_hash`) for counting unique visitors.

## Key decisions

- **Auth:** per-tenant API keys (`lcp_...`), shown once, stored hashed. A wrong or missing key gets 401. Another
  tenant's widget gets **404, not 403**, so IDs from other tenants can't even be confirmed to exist.
- **Rate limiting:** token buckets, in memory: per (IP, widget) burst 5, refill 1/s, and per widget burst 100,
  refill 20/s. A flood gets 429s. A human-paced request a second later and other visitors keep working.
- **Spam:** hidden honeypot field `website` plus a "filled in under 1.5 s" check when the widget sends `elapsed_ms`.
  Bots get the same 202 a human gets, so they learn nothing. The row is not stored, and `widgets.spam_blocked`
  goes up by one.
- **Geo fallback chain:** providers are tried in order from `GEO_PROVIDERS`, 2 s timeout each, results cached by
  IP. Mock providers (`mock_a`, `mock_b`) are deterministic for proofs; real ones are `ip_api` and `ipapi_co`.
- **Side effects:** a transactional outbox. The request only writes a job row. A worker sends the email or webhook,
  retries 3 times with exponential backoff, then marks the job `dead` and logs an `ALERT`. A broken SMTP server
  can't touch the request path.
- **Idempotency:** the widget sends an `Idempotency-Key` per submit attempt and reuses it on retry. A unique
  index means a retried POST returns the original row (200) instead of a duplicate lead.

## Non-goals

- **No form builder UI.** Widgets are created through the API. The dashboard is one read-only HTML table.
- No distributed rate limiter (one API process is enough here; Redis is the upgrade path).
- No real hosting, CDN or domain. The customer site is a second local origin (`:5500`).

## Changes after this was written

- Added a third, coarser **per-IP bucket** (burst 20, 4/s) checked *before* the widget lookup. Without it a flood
  with random widget ids would get a fresh per-(IP, widget) bucket each time and hit the database on every request.
- Host port for the API became configurable (`API_PORT`), after a port clash on the dev machine (see BUILDLOG).
- Webhook SSRF guard got its own switch (`ALLOW_PRIVATE_WEBHOOKS`) instead of piggy-backing on `DEV_CONTROLS`.
