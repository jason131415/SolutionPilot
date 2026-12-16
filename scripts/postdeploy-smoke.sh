#!/bin/sh
# ============================================================
# SolutionPilot post-deploy smoke (RC3-09)
#
# Run against a DEPLOYED public stack, from anywhere with curl:
#
#   PUBLIC_BASE_URL=https://app.example.com ./scripts/postdeploy-smoke.sh
#
# Checks (read-only — it NEVER creates/deletes projects, never calls the
# real LLM, never modifies production data):
#   GET /                          -> 200
#   GET /api/v1/health/live        -> 200
#   GET /api/v1/health/ready       -> 200
#   GET /api/v1/projects (no auth) -> 401
#   https scheme + valid TLS       -> PASS (http -> WARN unless SMOKE_REQUIRE_HTTPS=1)
#
# OPTIONAL authenticated smoke (read-only, off by default):
#   SMOKE_AUTH_EMAIL=... SMOKE_AUTH_PASSWORD=... ./scripts/postdeploy-smoke.sh
#   -> logs in, then GET /api/v1/projects with the token -> 200.
#
# Any FAIL exits non-zero (fail closed). No secrets are printed.
# ============================================================
set -u

BASE="${PUBLIC_BASE_URL:-}"
FAILED=0

pass() { echo "[PASS] $*"; }
fail() { echo "[FAIL] $*"; FAILED=1; }
warn() { echo "[WARN] $*"; }

if [ -z "$BASE" ]; then
  echo "[FAIL] PUBLIC_BASE_URL is required (e.g. https://app.example.com)" >&2
  exit 1
fi
# Strip a single trailing slash so path joins are clean.
BASE="${BASE%/}"
SMOKE_REQUIRE_HTTPS="${SMOKE_REQUIRE_HTTPS:-0}"

echo "==> RC3-09 post-deploy smoke against $BASE"

# --- scheme / TLS -----------------------------------------------------
case "$BASE" in
  https://*)
    if curl -fsS --max-time 15 -o /dev/null "$BASE/" 2>/dev/null; then
      pass "TLS handshake + GET / (https)"
    else
      fail "could not complete an HTTPS request to $BASE (TLS/connectivity)"
    fi
    ;;
  http://*)
    warn "plain HTTP mode — a public Beta must not serve login over HTTP"
    if [ "$SMOKE_REQUIRE_HTTPS" = "1" ]; then
      fail "SMOKE_REQUIRE_HTTPS=1 but PUBLIC_BASE_URL is http://"
    fi
    ;;
  *)
    fail "PUBLIC_BASE_URL must start with https:// or http://"
    ;;
esac

# --- unauthenticated checks -------------------------------------------
check_status() {
  label="$1"; expected="$2"; shift 2
  code="$(curl -sS --max-time 15 -o /dev/null -w '%{http_code}' "$@")"
  if [ "$code" = "$expected" ]; then
    pass "$label -> $expected"
  else
    fail "$label -> expected $expected, got $code"
  fi
}

check_status "GET /"                    200 "$BASE/"
check_status "GET /api/v1/health/live"  200 "$BASE/api/v1/health/live"
check_status "GET /api/v1/health/ready" 200 "$BASE/api/v1/health/ready"
check_status "GET /api/v1/projects (unauthenticated)" 401 "$BASE/api/v1/projects"

# --- optional authenticated smoke (read-only) -------------------------
if [ -n "${SMOKE_AUTH_EMAIL:-}" ] && [ -n "${SMOKE_AUTH_PASSWORD:-}" ]; then
  echo "==> authenticated smoke (read-only)"
  LOGIN_JSON="$(curl -sS --max-time 15 -X POST "$BASE/api/v1/auth/login" \
    -H 'Content-Type: application/json' \
    -d "{\"email\":\"$SMOKE_AUTH_EMAIL\",\"password\":\"$SMOKE_AUTH_PASSWORD\"}")"
  TOKEN="$(printf '%s' "$LOGIN_JSON" | sed -n 's/.*"access_token"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
  if [ -z "$TOKEN" ]; then
    fail "authenticated login failed (no access_token in response)"
  else
    pass "login issued access_token"
    code="$(curl -sS --max-time 15 -o /dev/null -w '%{http_code}' \
      -H "Authorization: Bearer $TOKEN" "$BASE/api/v1/projects")"
    if [ "$code" = "200" ]; then
      pass "GET /api/v1/projects with token -> 200"
    else
      fail "GET /api/v1/projects with token -> expected 200, got $code"
    fi
  fi
else
  echo "[SKIP] authenticated smoke (set SMOKE_AUTH_EMAIL + SMOKE_AUTH_PASSWORD to enable)"
fi

# ------------------------------------------------------------
echo ""
if [ "$FAILED" -eq 0 ]; then
  echo "RESULT: PASS"
  exit 0
else
  echo "RESULT: FAIL — investigate before opening the Beta wider" >&2
  exit 1
fi
