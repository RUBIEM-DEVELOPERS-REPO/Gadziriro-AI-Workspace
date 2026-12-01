"""Pluggable weight-op backend contract.

A :class:`WeightBackend` is the swappable *byte-and-metric producer* behind the
mock seams in :mod:`gadziriro.modelstudio.finetune`, :mod:`gadziriro.weighttools.ops`
and :mod:`gadziriro.modelstudio.export`. The control-plane functions keep every
registry / lineage / tracker call; only the production of artifact bytes (and, for
fine-tune, metrics) is delegated here.

Two implementations exist:

* :class:`~gadziriro.modelstudio.backends.mock.MockWeightBackend` — the default,
  deterministic, CPU-only producer (the original Phase-2 behaviour, relocated
  verbatim). Testable anywhere, no GPU.
* :class:`~gadziriro.modelstudio.backends.unsloth.UnslothWeightBackend` — dispatches
  a job to a GPU worker through the runtime adapter. It imports **no** ML library,
  so the sealed control plane never pulls in unsloth/torch.

Backend methods take already-resolved primitives (bytes, plain params) and return
new bytes, so this module has no dependency on the weight-tools enums and no import
cycle with its callers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ..base import TrainingSpec


@dataclass(frozen=True)
class FinetuneOutput:
    """A produced fine-tune artifact plus its training metrics."""

    data: bytes
    metrics: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class WeightBackend(Protocol):
    """Produces the bytes (and metrics) for each weight operation."""

    #: Stable identifier, also recorded as lineage ``hardware``.
    name: str

    def finetune(self, spec: TrainingSpec) -> FinetuneOutput:
        """Return the trained artifact bytes + metrics for ``spec``."""
        ...

    def merge(
        self, *, refs: list[str], weights: list[float] | None, blobs: list[bytes]
    ) -> bytes:
        """Return the merged artifact bytes for the resolved source ``blobs``."""

    def quantize(self, *, method: str, source_ref: str, blob: bytes) -> bytes:
        """Return the quantized artifact bytes for ``blob`` under ``method``."""

    def export(
        self,
        *,
        model_ref: str,
        checksum: str,
        fmt: str,
        lineage: dict[str, Any],
        blob: bytes,
    ) -> bytes:
        """Return the exported artifact bytes for a registered model.

        ``blob`` is the source model's stored bytes (used by a real converter; the
        mock backend builds its output from identity + lineage and ignores it).
        """
