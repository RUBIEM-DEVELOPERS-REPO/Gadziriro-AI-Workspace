"""Brain factory — pick the brain from settings (mirrors runtime.factory)."""

from __future__ import annotations

from ...audit.base import AuditSink
from ...core.config import Settings
from ...core.errors import GadziriroError
from ...policy.egress import EgressPolicy
from .base import BrainAdapter
from .frontier import FrontierBrain
from .local import LocalBrain
from .mock import MockBrain


def get_brain(
    settings: Settings, egress: EgressPolicy, audit: AuditSink
) -> BrainAdapter:
    """Return the configured brain.

    ``mock`` (default) is offline and deterministic; ``local`` talks to a
    localhost model (no egress); ``frontier`` talks to a cloud LLM and is gated by
    ``egress`` — it refuses at call time unless egress is enabled and in scope.
    """
    kind = settings.brain_kind.strip().lower()
    if kind == "mock":
        return MockBrain()
    if kind == "local":
        return LocalBrain(settings.brain_model, settings.local_brain_url)
    if kind == "frontier":
        return FrontierBrain(settings.brain_model, egress, audit)
    raise GadziriroError(f"unknown brain_kind: {settings.brain_kind!r}")
