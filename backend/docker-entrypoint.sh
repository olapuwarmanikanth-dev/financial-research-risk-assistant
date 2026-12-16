#!/bin/sh
# Migrate, load the synthetic sample and the demo runs (skipped when already present), serve.
set -eu
finrisk migrate
finrisk demo
exec uvicorn finrisk.api:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers
