#!/bin/sh
# ============================================================
# SolutionPilot production preflight (RC3-08)
#
# Run BEFORE deploying the Beta stack, from the repo root, to catch
# configuration problems while the blast radius is still zero:
#
#   ENV_FILE=.env.production ./scripts/production-preflight.sh
#
# Checks:
#   - production env file exists and APP_ENV=production
#   - every REQUIRED variable is set and is not an obvious placeholder
#   - the production compose overlay resolves (docker compose config)
#   - the production DB has NO host port publish
#
# Output is [PASS]/[FAIL] lines. SECRET VALUES ARE NEVER PRINTED. Any FAIL
# makes the script exit non-zero (fail closed).
#
# Requirements: docker compose v2, python3 (for the JSON port check).
# ============================================================
set -u

ENV_FILE="${ENV_FILE:-.env.production}"
FAILED=0

pass() { echo "[PASS] $*"; }
fail() { echo "[FAIL] $*"; FAILED=1; }
warn() { echo "[WARN] $*"; }

# Read a variable from the env file WITHOUT sourcing it (keeps secrets out of
# the shell environment and handles values that contain '=').
get_env() {
  sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1 | tr -d '"'
}

is_placeholder() {
  case "$1" in
    *CHANGE_ME*|*your-domain*|*example\.*|*sk-your-key*|*YOUR_*) return 0 ;;
    *) return 1 ;;
  esac
}

# ------------------------------------------------------------
echo "==> RC3-08 production preflight ($ENV_FILE)"

# python3 is guaranteed on the target (Linux) server; fall back to `python`
# so the same script also runs on a dev machine for local checks.
PYTHON_BIN="${PYTHON:-}"
if [ -z "$PYTHON_BIN" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN=python3
  else
    PYTHON_BIN=python
  fi
fi

if [ ! -f "$ENV_FILE" ]; then
  fail "production env file $ENV_FILE not found (cp .env.production.example .env.production)"
else
  pass "production env file $ENV_FILE exists"

  APP_ENV="$(get_env APP_ENV)"
  if [ "$APP_ENV" = "production" ]; then
    pass "APP_ENV=production"
  else
    fail "APP_ENV must be 'production', got '${APP_ENV:-<empty>}'"
  fi

  # --- Required secrets / config, placeholder-aware -------------------
  SECRET_KEY="$(get_env SECRET_KEY)"
  if [ -n "$SECRET_KEY" ]; then
    if is_placeholder "$SECRET_KEY"; then
      fail "SECRET_KEY looks like a placeholder (CHANGE_ME / your-domain / example.*)"
    else
      pass "SECRET_KEY configured"
    fi
  else
    fail "SECRET_KEY is empty"
  fi

  LLM_API_KEY="$(get_env LLM_API_KEY)"
  if [ -n "$LLM_API_KEY" ]; then
    if is_placeholder "$LLM_API_KEY"; then
      fail "LLM_API_KEY looks like a placeholder"
    else
      pass "LLM_API_KEY configured"
    fi
  else
    fail "LLM_API_KEY is empty"
  fi

  POSTGRES_PASSWORD="$(get_env POSTGRES_PASSWORD)"
  if [ -n "$POSTGRES_PASSWORD" ]; then
    if is_placeholder "$POSTGRES_PASSWORD"; then
      fail "POSTGRES_PASSWORD looks like a placeholder"
    else
      pass "POSTGRES_PASSWORD configured"
    fi
  else
    fail "POSTGRES_PASSWORD is empty"
  fi

  INITIAL_ADMIN_EMAIL="$(get_env INITIAL_ADMIN_EMAIL)"
  if [ -n "$INITIAL_ADMIN_EMAIL" ]; then
    pass "INITIAL_ADMIN_EMAIL configured"
  else
    fail "INITIAL_ADMIN_EMAIL is empty"
  fi

  INITIAL_ADMIN_PASSWORD="$(get_env INITIAL_ADMIN_PASSWORD)"
  if [ -n "$INITIAL_ADMIN_PASSWORD" ]; then
    if is_placeholder "$INITIAL_ADMIN_PASSWORD"; then
      fail "INITIAL_ADMIN_PASSWORD looks like a placeholder"
    else
      pass "INITIAL_ADMIN_PASSWORD configured"
    fi
  else
    fail "INITIAL_ADMIN_PASSWORD is empty"
  fi

  SMTP_HOST="$(get_env SMTP_HOST)"
  if [ -n "$SMTP_HOST" ]; then
    if is_placeholder "$SMTP_HOST"; then
      fail "SMTP_HOST looks like a placeholder"
    else
      pass "SMTP_HOST configured"
    fi
  else
    fail "SMTP_HOST is empty (public password reset requires SMTP)"
  fi

  for var in SMTP_PORT SMTP_USERNAME SMTP_PASSWORD SMTP_FROM; do
    value="$(get_env "$var")"
    if [ -n "$value" ]; then
      pass "$var configured"
    else
      fail "$var is empty"
    fi
  done
fi

# --- compose resolves -------------------------------------------------
echo "==> compose config"
if docker compose -f docker-compose.yml -f docker-compose.prod.yml \
     --env-file "$ENV_FILE" config --quiet 2>/dev/null; then
  pass "docker compose config parses"
else
  fail "docker compose config FAILED — fix .env.production / compose files"
fi

# --- production DB must not publish a host port -----------------------
DB_PORTS="$(docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  --env-file "$ENV_FILE" config --format json 2>/dev/null \
  | "$PYTHON_BIN" -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["services"]["db"].get("ports", [])))' 2>/dev/null)"
if [ "$DB_PORTS" = "[]" ] || [ "$DB_PORTS" = "" ]; then
  pass "production db has no host port publish"
else
  fail "production db publishes host ports: $DB_PORTS — remove the publish"
fi

# ------------------------------------------------------------
echo ""
if [ "$FAILED" -eq 0 ]; then
  echo "RESULT: PASS — ready for deployment"
  exit 0
else
  echo "RESULT: FAIL — fix the problems above before deploying" >&2
  exit 1
fi
