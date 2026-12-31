#!/usr/bin/env bash
# =============================================================================
# validate_gateway_config.sh — render the gateway config exactly like the
# gateway container does (nginx/render_config.sh, same environment, same
# mounts) and run `nginx -t` on it in a throwaway container, WITHOUT touching the
# running gateway. Run it before applying a template edit or a change to the
# gateway's .env values — a broken config otherwise takes the gateway down,
# every host with it, until rolled back. Apply with
# `docker compose up -d --force-recreate gateway`: a plain restart keeps the
# environment the container was created with, so it misses a .env change.
#
# Run from the repo root on the prod host:
#   ./scripts/validate_gateway_config.sh
# =============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"
[ -f .env ] || { echo "❌ .env not found"; exit 1; }

# A one-off container of the gateway service: compose gives it the service's
# image, environment, mounts and network. It publishes none of the service's
# ports, and --no-deps leaves the running stack alone.
docker compose run --rm --no-deps --entrypoint sh gateway \
    -c "sh /etc/nginx/render_config.sh && nginx -t"

echo "✅ rendered gateway config is valid — apply it with: docker compose up -d --force-recreate gateway"
