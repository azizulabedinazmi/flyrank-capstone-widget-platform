#!/bin/sh
# API container start: migrate, optionally seed, then serve.
set -e
alembic upgrade head
if [ "$SEED_DEMO" = "true" ]; then
  python -m scripts.seed
fi
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'
