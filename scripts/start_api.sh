#!/bin/sh
# Container start for the API: apply migrations, seed the demo org (idempotent), serve.
set -e
alembic upgrade head
python scripts/seed.py
exec uvicorn viva_api.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
