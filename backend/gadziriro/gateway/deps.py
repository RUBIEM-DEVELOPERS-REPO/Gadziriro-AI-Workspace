"""Gateway dependencies: JWT session cookie, principal resolution, RBAC.

The session is a stateless HS256 JWT carried in an httponly cookie
(:data:`COOKIE_NAME`). :func:`get_current_principal` decodes it into a
:class:`Principal`; :func:`require_role` builds a dependency that enforces a
role. Shared services (user store, session manager, audit sink) are read off
``app.state`` so tests can inject fakes via :func:`create_app`.
"""

from __future__ import annotations

import os
import secrets
from typing import Any, Callable

from fastapi import Request
from jose import JWTError, jwt

from ..audit.base import AuditSink
from ..auth.base import Principal, Role
from ..auth.store import SqlUserStore
from ..core.errors import AuthError, PolicyDenied
from ..sessions.manager import SessionManager

COOKIE_NAME = "gadz_session"
JWT_ALGORITHM = "HS256"
# A per-process fallback so dev works without configuration. Set
# GADZIRIRO_SECRET in any real deployment (tokens do not survive a restart
# otherwise).
_DEV_SECRET = secrets.token_urlsafe(32)


def get_secret() -> str:
    """Return the JWT signing secret (env ``GADZIRIRO_SECRET`` or a dev secret)."""
    return os.environ.get("GADZIRIRO_SECRET", _DEV_SECRET)


def issue_token(principal: Principal) -> str:
    """Encode ``principal`` into a signed session JWT."""
    claims: dict[str, Any] = {
        "sub": principal.user_id,
        "username": principal.username,
        "roles": [role.value for role in principal.roles],
    }
    return jwt.encode(claims, get_secret(), algorithm=JWT_ALGORITHM)


def principal_from_token(token: str) -> Principal:
    """Decode a session JWT into a :class:`Principal`.

    :raises AuthError: if the token is missing, malformed, or badly signed.
    """
    try:
        claims = jwt.decode(token, get_secret(), algorithms=[JWT_ALGORITHM])
    except JWTError as exc:
        raise AuthError("invalid session token") from exc
    try:
        roles = frozenset(Role(value) for value in claims.get("roles", []))
        return Principal(
            user_id=str(claims["sub"]),
            username=str(claims["username"]),
            roles=roles,
        )
    except (KeyError, ValueError) as exc:
        raise AuthError("malformed session token") from exc


def get_current_principal(request: Request) -> Principal:
    """Resolve the authenticated :class:`Principal` from the session cookie.

    :raises AuthError: if no valid session cookie is present.
    """
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise AuthError("not authenticated")
    return principal_from_token(token)


def require_role(role: Role) -> Callable[[Request], Principal]:
    """Build a dependency that requires ``role`` on the current principal.

    :raises PolicyDenied: if the authenticated principal lacks ``role``.
    """

    def _dependency(request: Request) -> Principal:
        principal = get_current_principal(request)
        if not principal.has_role(role):
            raise PolicyDenied(f"requires role: {role.value}")
        return principal

    return _dependency


def require_any_role(*roles: Role) -> Callable[[Request], Principal]:
    """Build a dependency that requires *any* of ``roles`` on the principal.

    Useful for routes open to more than one role (e.g. governance routes that
    both ``COMPLIANCE`` and ``ADMIN`` may reach).

    :raises PolicyDenied: if the principal holds none of ``roles``.
    """

    def _dependency(request: Request) -> Principal:
        principal = get_current_principal(request)
        if not any(principal.has_role(role) for role in roles):
            wanted = ", ".join(role.value for role in roles)
            raise PolicyDenied(f"requires one of role: {wanted}")
        return principal

    return _dependency


def get_user_store(request: Request) -> SqlUserStore:
    """Return the user store wired onto ``app.state``."""
    return request.app.state.user_store


def get_session_manager(request: Request) -> SessionManager:
    """Return the session manager wired onto ``app.state``."""
    return request.app.state.session_manager


def get_audit(request: Request) -> AuditSink:
    """Return the audit sink wired onto ``app.state``."""
    return request.app.state.audit


def get_object_store(request: Request) -> Any:
    """Return the shared Phase 1 object store wired onto ``app.state``."""
    return request.app.state.object_store


def get_registry(request: Request) -> Any:
    """Return the dataset/model registry wired onto ``app.state``."""
    return request.app.state.registry


def get_tracker(request: Request) -> Any:
    """Return the experiment tracker wired onto ``app.state``."""
    return request.app.state.tracker


def get_scheduler(request: Request) -> Any:
    """Return the job scheduler wired onto ``app.state``."""
    return request.app.state.scheduler


def get_mirror(request: Request) -> Any:
    """Return the package/model mirror wired onto ``app.state``."""
    return request.app.state.mirror


def get_backup_service(request: Request) -> Any:
    """Return the backup service wired onto ``app.state``."""
    return request.app.state.backup


def get_metrics(request: Request) -> Any:
    """Return the metrics registry wired onto ``app.state``."""
    return request.app.state.metrics


def get_export_policy(request: Request) -> Any:
    """Return the export-approval policy wired onto ``app.state``."""
    return request.app.state.export_policy


def get_settings(request: Request) -> Any:
    """Return the runtime settings wired onto ``app.state``."""
    return request.app.state.settings


def get_incident_service(request: Request) -> Any:
    """Return the Phase 2 incident-response service wired onto ``app.state``."""
    return request.app.state.incident_service


def get_update_manager(request: Request) -> Any:
    """Return the Phase 3 signed-update manager wired onto ``app.state``."""
    return request.app.state.update_manager


def get_dataset_acl_store(request: Request) -> Any:
    """Return the Phase 3 per-dataset ACL store wired onto ``app.state``."""
    return request.app.state.dataset_acl_store


def get_dpia_service(request: Request) -> Any:
    """Return the Phase 3 DPIA service wired onto ``app.state``."""
    return request.app.state.dpia_service


def get_plugin_registry(request: Request) -> Any:
    """Return the Phase 4 plug-in registry wired onto ``app.state``."""
    return request.app.state.plugin_registry


def get_orchestrator(request: Request) -> Any:
    """Return the Train Studio orchestrator wired onto ``app.state``."""
    return request.app.state.orchestrator


def get_egress_policy(request: Request) -> Any:
    """Return the egress policy wired onto ``app.state``."""
    return request.app.state.egress_policy
