#!/bin/sh
# SolutionPilot backend entrypoint (Sprint 46).
#
# Resolve the nginx reverse proxy's container IP so uvicorn trusts
# X-Forwarded-For only from nginx — the single component that overwrites the
# header with the real client address. Since Sprint 50 (P1-15) nginx's IP is
# pinned to a static address in docker-compose.yml (networks.default.ipv4_address),
# so this startup resolution stays correct even if nginx is recreated — without
# the pin, a fresh nginx container could take a new IP and uvicorn would stop
# trusting the header, silently degrading per-IP rate limiting.
#
# Falls back to "none" (trust no proxy headers) when nginx is not reachable —
# e.g. `docker compose exec backend` direct testing — which keeps uvicorn's
# default behaviour of ignoring forwarding headers.

set -e

alembic upgrade head

NGINX_IP=$(getent hosts nginx | awk '{print $1}' | head -1)
if [ -z "$NGINX_IP" ]; then
  NGINX_IP="none"
fi

echo "[entrypoint] trusted proxy IP for X-Forwarded-For: $NGINX_IP" >&2

exec uvicorn app.main:app --host 0.0.0.0 --port 8000 \
  --proxy-headers --forwarded-allow-ips="$NGINX_IP"
