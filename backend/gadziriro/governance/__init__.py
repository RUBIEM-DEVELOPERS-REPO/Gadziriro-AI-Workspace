"""Data governance: sensitivity labels, ingestion, retention, DSAR (Phase 1).

``labels`` is imported eagerly because it is a leaf (no registry dependency) and
``registry.base`` imports it. The other submodules import ``registry.base``, so
re-exporting them eagerly here would form a cycle (``registry.base`` ->
``governance.labels`` -> this ``__init__`` -> ``dsar``/``ingest`` ->
``registry.base`` mid-init). They are exposed lazily via PEP 562 instead, so the
public ``from gadziriro.governance import ...`` paths keep working.
"""

from __future__ import annotations

import importlib
from typing import Any

from .labels import SensitivityLabel

__all__ = [
    "SensitivityLabel",
    "ingest_dataset",
    "RetentionPolicy",
    "apply_retention",
    "find_subject_models",
    "erase_subject",
]

_LAZY = {
    "erase_subject": "dsar",
    "find_subject_models": "dsar",
    "ingest_dataset": "ingest",
    "RetentionPolicy": "retention",
    "apply_retention": "retention",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(importlib.import_module(f".{module}", __name__), name)
