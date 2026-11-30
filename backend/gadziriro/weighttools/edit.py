"""Direct model editing: ROME/MEMIT-style targeted weight edits (FR-12).

Phase 2/4 is mock-backed. A real implementation would locate the MLP weights
that store a given factual association and rewrite them in place (ROME) or in a
batch (MEMIT). Here the edit is a deterministic, metadata-level transform on the
opaque model byte blob — same as :mod:`gadziriro.weighttools.ops` — so tests stay
stable and the lineage record stays truthful about *what* was edited.

Each edit produces a brand-new registered :class:`ModelVersion` whose
:class:`LineageRecord` carries ``params={"op": "edit", "edits": [...]}`` and the
source's ``dataset_refs``, keeping every derived artifact traceable and
DSAR-reachable via lineage. The registry is append-only: an edit never mutates
the source version, so rolling an edit back is simply pinning the prior ref.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any

from ..core.crypto import sha256_hex
from ..core.errors import GadziriroError
from ..registry.base import LineageRecord, ModelVersion
from ..registry.store import ObjectStoreRegistry
from .ops import _model_bytes, _resolve, _with_meta


@dataclass(frozen=True)
class FactEdit:
    """A single (subject, relation, target) association to rewrite into a model.

    Example: ``FactEdit("Eiffel Tower", "is located in", "Rome")`` makes the
    edited model answer the relation with ``target`` instead of its prior belief.
    """

    subject: str
    relation: str
    target: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def apply_edits(
    registry: ObjectStoreRegistry,
    ref: str,
    edits: list[FactEdit],
    out_name: str,
) -> ModelVersion:
    """Apply targeted fact edits to a model version, producing a new version.

    The rewrite is simulated: the source blob is combined deterministically with
    a canonical header describing the edits, so the same source and the same
    edits always yield the same output bytes (hence the same checksum). Lineage
    carries ``params={"op": "edit", "edits": [...], "source": ref}`` and the
    source's ``dataset_refs``; sensitivity is inherited from the source.

    Raises :class:`GadziriroError` for an empty ``edits`` list and
    :class:`~gadziriro.core.errors.NotFound` for an unknown ``ref``.
    """
    if not edits:
        raise GadziriroError("apply_edits requires at least one FactEdit")

    source = _resolve(registry, ref)
    blob = _model_bytes(registry, source)

    edit_dicts = [e.as_dict() for e in edits]
    spec = json.dumps({"source": ref, "edits": edit_dicts}, sort_keys=True).encode(
        "utf-8"
    )
    new_blob = b"GADZEDIT1:" + spec + b":" + blob

    lineage = LineageRecord(
        dataset_refs=source.lineage.dataset_refs,
        code_ref="weighttools.edit",
        params={"op": "edit", "edits": edit_dicts, "source": ref},
        hardware="mock",
        run_id=f"edit-{sha256_hex(new_blob)[:12]}",
    )
    model = registry.add_model(
        out_name, new_blob, lineage=lineage, sensitivity=source.sensitivity
    )
    return _with_meta(
        model,
        {
            "op": "edit",
            "source": ref,
            "edits": edit_dicts,
            "edit_count": len(edit_dicts),
            "original_bytes": len(blob),
            "edited_bytes": len(new_blob),
        },
    )


def summarize_edits(edits: list[FactEdit]) -> list[dict[str, Any]]:
    """Return a JSON-able summary of ``edits`` for transcripts / audit meta."""
    return [e.as_dict() for e in edits]
