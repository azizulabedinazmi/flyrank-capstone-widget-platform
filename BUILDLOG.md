# BUILDLOG: AI usage, honestly

**Tool:** Claude (Claude Code, the desktop app's coding agent), used as a pair programmer for the whole build:
design doc, code, tests, Docker setup, probe script and docs. I set the direction from the brief (Python/FastAPI
lane, Postgres, one-command Compose). I reviewed the output, ran everything myself, and checked each requirement
against real output in EVIDENCE.md.

## Where AI helped

| Area | What it did |
|---|---|
| Design | Turned the brief into the one-page `DESIGN.md`: three request paths, tables and indexes, the outbox idea, the non-goal |
| Boilerplate | SQLAlchemy models, the hand-written Alembic migration, Pydantic schemas, routers |
| Hard parts | Pure-ASGI body-size middleware (buffers and counts streamed bytes, not just `Content-Length`), the token bucket, the CORS middleware for public paths only |
| Widget JS | Loader + bundle split, Shadow DOM rendering, honeypot, `Idempotency-Key` retry |
| Tests & probes | The 27 pytest tests (fake clock for the rate limiter) and `scripts/probes.sh` |

## Where AI was wrong, and what changed

1. **Too-clever validators.** The first `schemas.py` attached Pydantic validators as
   `field_validator(...)(classmethod(lambda ...))`. It worked but I could not have explained it in a review, so it
   was rewritten as plain `@field_validator` methods.
2. **Alembic silenced the app's loggers.** Two tests failed: the `ALERT` and `EMAIL` log lines were never captured.
   Cause: `fileConfig()` in `migrations/env.py` defaults to `disable_existing_loggers=True`, and the tests run the
   migrations after the app modules are imported. Fixed with `disable_existing_loggers=False`.
3. **Migrations crashed in Docker** (`ModuleNotFoundError: No module named 'app'`). The `alembic` CLI doesn't put
   the project root on `sys.path`; the AI's `alembic.ini` lacked `prepend_sys_path = .`. Caught on the first
   `docker compose up`.
4. **"Nothing renders" was not a code bug.** The customer page loaded but showed no widget; `/health` returned a
   plain-text 404. Another Windows program was already bound to `127.0.0.1:8000`, in front of Docker's
   `0.0.0.0:8000`. Fix: the host port is now configurable (`API_PORT`). It's documented in the README and in
   EVIDENCE.md.
5. **The first probe script hid the response bodies.** `curl -o /dev/stdout` printed nothing under Git Bash on
   Windows. Removed the flag.
6. **The first rate-limit burst was a bad test.** It sent 20 requests one by one. On Windows each curl takes
   ~250 ms, so the bucket refilled mid-burst (`201 201 … 429 201 429 …`). That is correct behaviour but weak
   evidence. The probe now fires the 20 requests in parallel, like a real flood: 5 × 201, 15 × 429.
7. **SSRF guard tied to the wrong switch.** The webhook private-address check was first skipped whenever
   `DEV_CONTROLS` was on. Fault injection and SSRF policy are unrelated, so it got its own
   `ALLOW_PRIVATE_WEBHOOKS` setting.

## Decisions I made (and can defend)

- **Outbox over "try/except around send_email".** Catching the exception would also satisfy probe 5. But the
  request would still wait on a slow SMTP server, and a crash between the commit and the send would lose the
  notification. The job row is written in the same transaction as the lead, so it is never lost and never in the
  request path.
- **Token bucket, not a fixed window.** "A normal request right after still succeeds": a bucket refills
  continuously, so a human retrying a second later gets through, while a flood stays capped.
- **404 for other tenants' widgets, not 403.** It doesn't confirm that an id exists.
- **Spam gets a fake 201.** A rejection would teach the bot which field gave it away.
- **Mock geo providers by default.** The brief asks for a deterministic fallback proof. Localhost IPs also get no
  answer from the real APIs. The real providers are one env var away and were checked by hand (EVIDENCE.md).

## Code I should be able to explain line by line

`app/services/ratelimit.py` (`hit`), `app/middleware.py` (both classes), `app/services/submissions.py` (`submit`
and the `IntegrityError` race), `app/services/geo.py` (`GeoEnricher.lookup`), `app/worker.py` (`run_once`),
`app/repositories/jobs.py` (`claim_due`, `SKIP LOCKED`), `app/services/bundle.py` (the loader string).
