"""FastAPI gateway — the single HTTP entry point (FR wiring).

:func:`create_app` builds the application and lets callers inject the user store,
session manager, and audit sink (tests pass fakes / temp sqlite); missing deps
default to the production wiring (sqlite user store, mock-or-docker runtime,
hash-chained audit log). A module-level ``app = create_app()`` keeps the
``gadziriro.gateway.app:app`` import path that the Makefile, Dockerfile, and CI
depend on.

Cross-cutting concerns live here: the project exception hierarchy is translated
to HTTP status codes, a token-bucket rate limiter guards every route, and CORS
is opened for the Vite dev origin.
"""

from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from nacl.signing import SigningKey

from ..access.dataset_acl import DatasetAclStore
from ..audit.base import AuditSink
from ..audit.log import AuditLog
from ..auth.store import SqlUserStore
from ..compliance.dpia import DpiaService
from ..core.config import Settings, load_settings
from ..core.errors import AuthError, GadziriroError, NotFound, PolicyDenied
from ..core.objectstore import LocalObjectStore, ObjectStore
from ..incident.response import IncidentService
from ..licence.key import LicenceError
from ..mirror.store import ObjectStoreMirror
from ..observability.metrics import MetricsRegistry
from ..ops.backup import BackupService
from ..orchestrator.brain.factory import get_brain
from ..orchestrator.loop import Orchestrator
from ..orchestrator.session import ObjectStoreSessionStore
from ..plugins.kit import PluginRegistry
from ..policy.egress import EgressPolicy
from ..policy.exports import ExportPolicy
from ..registry.store import ObjectStoreRegistry
from ..runtime.factory import get_runtime_adapter
from ..scheduler.base import Quota, QuotaExceeded
from ..scheduler.queue import Scheduler
from ..sessions.manager import SessionManager
from ..tracking.store import ObjectStoreTracker
from ..updates.apply import UpdateManager
from . import routes  # noqa: F401 - import registers every route module's router
from .ratelimit import TokenBucketMiddleware
from .registry import registered_routers

VITE_DEV_ORIGIN = "http://localhost:5173"


def _dev_signing_key(purpose: str) -> SigningKey:
    """Ed25519 dev signing key for signed updates / plug-ins.

    Production ships the customer's trusted publisher *verify* key and never holds
    the signing key. For local testing, setting ``GADZIRIRO_DEV_SIGNING_SEED``
    derives a stable keypair (so an operator can mint bundles the running server
    accepts); unset, a throwaway key is generated per process.
    """
    import hashlib
    import os

    seed = os.environ.get("GADZIRIRO_DEV_SIGNING_SEED")
    if seed:
        material = hashlib.sha256(f"{seed}:{purpose}".encode("utf-8")).digest()
        return SigningKey(material)
    return SigningKey.generate()


def _install_exception_handlers(app: FastAPI) -> None:
    """Map the project exception hierarchy onto HTTP status codes."""

    def _handler(status_code: int):
        async def handle(_: Request, exc: Exception) -> JSONResponse:
            return JSONResponse({"detail": str(exc)}, status_code=status_code)

        return handle

    # Most specific first; GadziriroError is the catch-all for the rest.
    app.add_exception_handler(AuthError, _handler(401))
    app.add_exception_handler(PolicyDenied, _handler(403))
    app.add_exception_handler(LicenceError, _handler(403))
    app.add_exception_handler(NotFound, _handler(404))
    app.add_exception_handler(QuotaExceeded, _handler(429))
    app.add_exception_handler(GadziriroError, _handler(400))


def create_app(
    settings: Optional[Settings] = None,
    *,
    user_store: Optional[SqlUserStore] = None,
    session_manager: Optional[SessionManager] = None,
    audit: Optional[AuditSink] = None,
    object_store: Optional[ObjectStore] = None,
    registry: Optional[ObjectStoreRegistry] = None,
    tracker: Optional[ObjectStoreTracker] = None,
    scheduler: Optional[Scheduler] = None,
    mirror: Optional[ObjectStoreMirror] = None,
    backup: Optional[BackupService] = None,
    metrics: Optional[MetricsRegistry] = None,
    export_policy: Optional[ExportPolicy] = None,
    incident_service: Optional[IncidentService] = None,
    orchestrator: Optional[Orchestrator] = None,
) -> FastAPI:
    """Build the gateway application.

    Any dependency may be injected (tests pass fakes, temp-sqlite stores, and
    temp data dirs); whatever is omitted is built from ``settings`` (defaulting
    to :func:`load_settings`). The Phase 1 services (registry, tracker,
    scheduler, mirror, backup, metrics, export policy) default to instances
    rooted under ``settings.data_dir`` — the registry, tracker and mirror share a
    single :class:`~gadziriro.core.objectstore.LocalObjectStore` at
    ``<data_dir>/objectstore``. Dependencies are stored on ``app.state`` and read
    by the route dependencies.
    """
    settings = settings or load_settings()
    settings.ensure_dirs()

    audit = audit or AuditLog(settings=settings)
    user_store = user_store or SqlUserStore(settings)
    session_manager = session_manager or SessionManager(
        get_runtime_adapter(settings), audit=audit
    )

    # Phase 1 services. Registry, tracker and mirror share one object store;
    # keys never collide (datasets/ models/ runs/ vs package/ model/).
    object_store = object_store or LocalObjectStore(settings.data_dir / "objectstore")
    registry = registry or ObjectStoreRegistry(object_store)
    tracker = tracker or ObjectStoreTracker(object_store)
    scheduler = scheduler or Scheduler(
        get_runtime_adapter(settings), quota=Quota(), audit=audit
    )
    mirror = mirror or ObjectStoreMirror(object_store)
    backup = backup or BackupService(
        settings.data_dir, backup_dir=settings.data_dir / "backups"
    )
    metrics = metrics or MetricsRegistry()
    export_policy = export_policy or ExportPolicy(audit=audit)
    # Phase 2: a single in-memory incident-response service shared across requests.
    incident_service = incident_service or IncidentService(audit=audit)

    # Phase 3: singletons shared across requests. The update verify key is a
    # throwaway dev key generated per process; production replaces
    # ``app.state.update_manager`` with one holding the customer's real verify
    # key. ``app.state.update_dev_signing_key`` lets dev/tests mint bundles this
    # manager accepts.
    dpia_service = DpiaService()
    dataset_acl_store = DatasetAclStore()
    dev_signing_key = _dev_signing_key("update")
    update_manager = UpdateManager(
        verify_key=dev_signing_key.verify_key, current_version="0.1.0", audit=audit
    )
    # Phase 4 plug-in kit. In production the verify key is the customer's trusted
    # publisher key; the dev signing key below lets dev/tests mint signed bundles.
    plugin_dev_key = _dev_signing_key("plugin")
    plugin_registry = PluginRegistry(verify_key=plugin_dev_key.verify_key, audit=audit)

    # Train Studio (chat-driven weight-training). The egress policy is the privacy
    # spine for the frontier brain: default-deny, master switch = settings.allow_egress,
    # api.anthropic.com allow-listed so an opted-in deployment can reach the frontier
    # model and nothing else. The brain is chosen by settings.brain_kind (mock by
    # default — offline). The orchestrator shares the Phase-1 registry/tracker/store.
    egress_policy = EgressPolicy(
        allow_rules=["api.anthropic.com"],
        enabled_egress=settings.allow_egress,
    )
    if orchestrator is None:
        brain = get_brain(settings, egress_policy, audit)
        session_store = ObjectStoreSessionStore(object_store)
        orchestrator = Orchestrator(
            registry,
            tracker,
            audit,
            brain,
            session_store,
            object_store=object_store,
        )

    app = FastAPI(title="Gadziriro AI Workspace", version="0.1.0")
    app.state.settings = settings
    app.state.audit = audit
    app.state.user_store = user_store
    app.state.session_manager = session_manager
    app.state.object_store = object_store
    app.state.registry = registry
    app.state.tracker = tracker
    app.state.scheduler = scheduler
    app.state.mirror = mirror
    app.state.backup = backup
    app.state.metrics = metrics
    app.state.export_policy = export_policy
    app.state.incident_service = incident_service
    app.state.dpia_service = dpia_service
    app.state.dataset_acl_store = dataset_acl_store
    app.state.update_manager = update_manager
    app.state.update_dev_signing_key = dev_signing_key  # dev only; see above
    app.state.plugin_registry = plugin_registry
    app.state.plugin_dev_signing_key = plugin_dev_key  # dev only; see above
    app.state.egress_policy = egress_policy
    app.state.orchestrator = orchestrator

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[VITE_DEV_ORIGIN],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(TokenBucketMiddleware)

    _install_exception_handlers(app)

    mounted: set[int] = set()
    for prefix, router in registered_routers():
        if id(router) in mounted:
            continue
        mounted.add(id(router))
        app.include_router(router, prefix=prefix)

    return app


app = create_app()
