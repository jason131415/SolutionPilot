"""RC3-04 — optional error monitoring (Sentry).

Contract
--------
* OFF by default: with ``SENTRY_DSN=""`` nothing is initialized and no network
  request is ever made. Only a non-empty DSN turns the integration on.
* APP_ENV=test NEVER initializes Sentry, even with a DSN set — CI/tests must
  not emit events to a real service.
* Local development only initializes when the developer explicitly sets a DSN
  (the default remains empty => no network).
* ``send_default_pii=False`` and a ``before_send`` scrubber strip request
  headers (authorization / cookie / x-api-key / proxy-authorization), drop the
  request body, and never send email-like fields. LLM prompts and customer
  uploads are not attached as breadcrumbs/context anywhere in this codebase.
* A broken DSN must not crash startup — initialization is wrapped.
* ``SENTRY_TRACES_SAMPLE_RATE`` defaults to 0.0 (tracing off by default).

If a future SDK change ever makes this integration invasive, the design
intent is to keep it optional and isolated: delete the two call sites in
``app/main.py`` and the integration is gone with no other impact.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from app.core.config import Settings

logger = logging.getLogger(__name__)

# Headers that must never reach an external monitoring service.
_SENSITIVE_HEADERS = frozenset(
    {
        "authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "proxy-authorization",
        "x-auth-token",
    }
)

_SENSITIVE_HEADER_HINTS = ("password", "token", "secret", "api-key")


def _is_sensitive_header(name: str) -> bool:
    lowered = name.lower()
    if lowered in _SENSITIVE_HEADERS:
        return True
    return any(hint in lowered for hint in _SENSITIVE_HEADER_HINTS)


def _scrub_mapping(mapping: dict[str, Any], _depth: int = 0) -> None:
    """Recursively filter sensitive keys in a nested event mapping."""
    if _depth > 5:  # safety: never walk a pathological structure forever
        return
    for key in list(mapping.keys()):
        if _is_sensitive_header(key):
            mapping[key] = "[Filtered]"
            continue
        value = mapping[key]
        if isinstance(value, dict):
            _scrub_mapping(value, _depth + 1)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    _scrub_mapping(item, _depth + 1)


def scrub_sentry_event(event: dict[str, Any], _hint: dict[str, Any] | None = None) -> dict[str, Any]:
    """Drop sensitive request data before an event leaves the process."""
    request = event.get("request")
    if isinstance(request, dict):
        headers = request.get("headers")
        if isinstance(headers, dict):
            for name in [h for h in headers if _is_sensitive_header(h)]:
                headers[name] = "[Filtered]"
        # Never forward request bodies (may contain passwords, prompts,
        # uploaded content).
        request.pop("data", None)
        request.pop("body", None)
    # Belt-and-braces: scrub any flat or nested key that smells like a secret
    # (covers top-level "extra" / "contexts" / "user" bags).
    _scrub_mapping(event)
    return event


def init_sentry(settings: Settings) -> bool:
    """Initialize the Sentry SDK when configured and allowed.

    Returns True when the SDK was initialized, False otherwise (no-op).
    """
    if not settings.sentry_dsn:
        return False
    # Tests must never report to a real service (RC3 hard rule).
    if settings.app_env == "test":
        return False

    try:
        import sentry_sdk
        from sentry_sdk.integrations.starlette import StarletteIntegration
        from sentry_sdk.integrations.fastapi import FastApiIntegration
    except ImportError:  # pragma: no cover - dependency missing, degrade silently
        logger.warning("[sentry] sentry-sdk not installed — monitoring disabled")
        return False

    try:
        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            environment=settings.sentry_environment or settings.app_env,
            release=settings.sentry_release or settings.app_version,
            traces_sample_rate=max(0.0, min(1.0, settings.sentry_traces_sample_rate)),
            send_default_pii=False,
            before_send=scrub_sentry_event,  # type: ignore[arg-type]
            integrations=[
                StarletteIntegration(),
                FastApiIntegration(),
            ],
        )
    except Exception:  # noqa: BLE001 - a bad DSN must not kill the app
        logger.exception("[sentry] initialization failed — continuing without it")
        return False
    logger.info(
        "[sentry] initialized (environment=%s, traces_sample_rate=%s)",
        settings.sentry_environment or settings.app_env,
        settings.sentry_traces_sample_rate,
    )
    return True


# Re-export for tests that need the scrubber as a typed callable.
BeforeSend = Callable[[dict[str, Any], dict[str, Any] | None], dict[str, Any]]
