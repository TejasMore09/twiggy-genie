#!/usr/bin/env bash
# How the server starts on Render: update the database, load the menu, then serve.
# If a step fails the script stops, and Render keeps the previous version running.
set -euo pipefail

# Render points this at an environment we do not use, and uv warns about it on every command.
unset VIRTUAL_ENV

uv run --no-sync alembic upgrade head
uv run --no-sync python -m app.seed

# exec lets uvicorn receive Render's stop signal, so open requests can finish.
exec uv run --no-sync uvicorn app.main:create_app --factory \
  --host 0.0.0.0 --port "$PORT" --proxy-headers --forwarded-allow-ips='*'
