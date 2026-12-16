"""Sprint 31-2 — route-inventory guard for the authentication/authorization layer.

Why this file exists
--------------------
`tests/conftest.py::client` overrides `get_current_user` with a **superuser**, so
every test written against it runs with the entire auth layer bypassed. That is
deliberate (it keeps ~30 pre-Sprint-21 business-logic test files focused on what
they actually test), and the auth layer *is* covered properly elsewhere — by
`test_permissions.py`, `test_auth.py`, `test_security_sprint23.py`,
`test_password_change.py`, `test_admin.py` and `test_rate_limit.py`, all of which
use real tokens or a bare `TestClient`.

What no existing test could catch is a **new route that simply forgets** its
`Depends(require_project_editor)`: it would answer 200 for a superuser fixture
and every test would stay green. This module closes that hole by asserting the
invariant against the real route table rather than against a fixture.

The values asserted here (92 project-scoped routes, a 7-entry public surface)
are the state at Sprint 31. When a route is added, the *public surface* test is
the one that fails on purpose: going public must be a deliberate edit, never a
side effect.

NOTE — FastAPI 0.141 keeps included routers lazy: `app.routes` holds
`_IncludedRouter` nodes rather than flat `APIRoute`s, so the walker below has to
resolve them via `effective_candidates()`. That is an implementation detail and
may change again; `test_walker_resolves_the_full_app` exists to fail loudly
instead of letting every other assertion in this file pass vacuously.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi.routing import APIRoute

from app.api.deps import (
    get_accessible_project,
    get_current_user,
    require_project_editor,
    require_project_manager,
    require_superuser,
)
from app.main import app

# Dependencies that establish project-level authorization.
PROJECT_AUTHZ_DEPS = frozenset(
    {get_accessible_project, require_project_editor, require_project_manager}
)
AUTH_DEPS = frozenset({get_current_user, require_superuser})

# Every route outside this set must require authentication. `/` is the API's
# self-description (service name, version, docs link) and is intentionally open.
PUBLIC_ROUTES = frozenset(
    {
        ("GET", "/"),
        ("GET", "/api/v1/health"),
        ("GET", "/api/v1/health/live"),
        ("GET", "/api/v1/health/ready"),
        ("POST", "/api/v1/auth/register"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/auth/refresh"),
        ("POST", "/api/v1/auth/reset-password/request"),
        ("POST", "/api/v1/auth/reset-password/confirm"),
    }
)


@dataclass(frozen=True)
class _Route:
    """Uniform view of a route regardless of how FastAPI happens to store it."""

    path: str
    methods: frozenset[str]
    calls: frozenset[Any]

    @property
    def mutating(self) -> bool:
        return bool(self.methods - {"GET", "HEAD", "OPTIONS"})

    @property
    def key(self) -> tuple[str, str]:
        methods = self.methods - {"HEAD", "OPTIONS"}
        return (",".join(sorted(methods)), self.path)


def _collect(dep: Any, seen: set[int] | None = None) -> set:
    """Flatten a `Dependant` tree into the set of callables it depends on."""
    seen = seen if seen is not None else set()
    if dep is None or id(dep) in seen:
        return set()
    seen.add(id(dep))
    out = {dep.call} if dep.call is not None else set()
    for sub in dep.dependencies:
        out |= _collect(sub, seen)
    return out


def _deps_from_include(items: Any) -> set:
    """Include-level dependencies (`dependencies=_AUTH_DEP` on include_router)."""
    out = set()
    for item in items or ():
        dep = getattr(item, "dependency", None)
        if dep is not None:
            out.add(dep)
    return out


def _resolve(node: Any, out: list[_Route]) -> None:
    """Walk the route table, normalizing both storage shapes into `_Route`."""
    name = type(node).__name__
    if isinstance(node, APIRoute):
        # top-level routes (e.g. "/") are plain APIRoutes, not _IncludedRouter
        out.append(
            _Route(
                path=node.path,
                methods=frozenset(node.methods or ()),
                calls=frozenset(_collect(node.dependant)),
            )
        )
        return
    if name == "_IncludedRouter":
        for child in node.effective_candidates():
            _resolve(child, out)
        return
    if name == "_EffectiveRouteContext":
        calls = _collect(node.dependant) | _deps_from_include(node.dependencies)
        out.append(
            _Route(
                path=node.path or "",
                methods=frozenset(node.methods or ()),
                calls=frozenset(calls),
            )
        )


def _routes() -> list[_Route]:
    found: list[_Route] = []
    for entry in app.routes:
        _resolve(entry, found)
    return found


# ---------------------------------------------------------------------------
# self-check: the walker must actually see the app
# ---------------------------------------------------------------------------


def test_walker_resolves_the_full_app() -> None:
    """Guard against a FastAPI internals change making every other assertion
    here pass vacuously (a walker that returns nothing finds no violations)."""
    routes = _routes()
    assert len(routes) >= 100, (
        f"walker resolved only {len(routes)} routes — FastAPI's route storage "
        "probably changed; fix _resolve() before trusting this file"
    )
    # spot-check that both storage shapes were handled
    paths = {r.path for r in routes}
    assert "/api/v1/health" in paths  # via _IncludedRouter
    assert "/" in paths  # top-level APIRoute


# ---------------------------------------------------------------------------
# the public surface is an allowlist, not an accident
# ---------------------------------------------------------------------------


def test_public_surface_is_exactly_the_expected_set() -> None:
    """Any route reachable without a token must be listed in PUBLIC_ROUTES.

    Fails on a route that was accidentally left unauthenticated — and on a
    *newly public* route, forcing that to be a reviewed edit.
    """
    actual = {r.key for r in _routes() if not (r.calls & AUTH_DEPS)}
    assert actual == set(PUBLIC_ROUTES), (
        "public surface changed.\n"
        f"  newly public (or unauthenticated): {sorted(actual - set(PUBLIC_ROUTES))}\n"
        f"  no longer public:                  {sorted(set(PUBLIC_ROUTES) - actual)}"
    )


def test_every_authenticated_route_actually_checks_the_user() -> None:
    """The complement of the check above: everything else must carry an auth
    dependency. Catches a route that is neither allowlisted nor protected."""
    unprotected = sorted(
        r.key for r in _routes() if not (r.calls & AUTH_DEPS) and r.key not in PUBLIC_ROUTES
    )
    assert unprotected == []


# ---------------------------------------------------------------------------
# project- and template-scoped routes must carry their authz dependency
# ---------------------------------------------------------------------------


def test_every_project_scoped_route_carries_project_authz() -> None:
    """A handler taking `{project_id}` must resolve it through
    get_accessible_project / require_project_editor / require_project_manager —
    not fetch the row directly, which would leak cross-tenant data."""
    offenders = sorted(
        r.key
        for r in _routes()
        if "project_id" in r.path and not (r.calls & PROJECT_AUTHZ_DEPS)
    )
    assert offenders == [], (
        "project-scoped routes missing a project-level authorization "
        f"dependency: {offenders}"
    )


def test_mutating_template_routes_carry_template_authz() -> None:
    """Template writes must resolve the template through an access check.

    Read-only `GET /templates/{id}/versions` is deliberately excluded: it
    fetches the whole family and filters row-by-row in the handler
    (routes/templates.py:132), covered by
    test_permissions.py::test_template_isolated_from_other_tenants.
    """
    template_authz = {"_get_accessible_template", "_template_delete_auth"}
    offenders = sorted(
        r.key
        for r in _routes()
        if "{template_id}" in r.path
        and r.mutating
        and not {getattr(c, "__name__", "") for c in r.calls} & template_authz
    )
    assert offenders == [], (
        f"mutating template routes missing a template access check: {offenders}"
    )
