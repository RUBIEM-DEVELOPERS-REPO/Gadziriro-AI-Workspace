"""Weight-backend selection (mirrors ``runtime.factory.get_runtime_adapter``).

``training_backend="mock"`` (default) returns the deterministic CPU backend;
``"unsloth"`` returns the GPU-worker backend, built over the configured runtime
adapter. The unsloth import is lazy so the sealed control plane never loads it
unless explicitly selected (and even then that module imports no ML library).
"""

from __future__ import annotations

from ...core.config import Settings
from ...core.errors import GadziriroError
from .base import WeightBackend
from .mock import MockWeightBackend


def get_weight_backend(settings: Settings) -> WeightBackend:
    """Return the weight-op backend named by ``settings.training_backend``."""
    kind = settings.training_backend.strip().lower()
    if kind == "mock":
        return MockWeightBackend()
    if kind == "unsloth":
        from ...runtime.factory import get_runtime_adapter
        from .unsloth import UnslothWeightBackend

        return UnslothWeightBackend(settings, get_runtime_adapter(settings))
    raise GadziriroError(f"unknown training_backend: {settings.training_backend!r}")
