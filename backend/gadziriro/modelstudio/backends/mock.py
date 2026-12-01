"""Deterministic, CPU-only weight-op backend (the default).

This is the original Phase-2 behaviour, relocated behind the :class:`WeightBackend`
seam **verbatim**: identical specs/blobs yield byte-identical artifacts and the same
registry checksum (FR-09). No GPU, no network, testable anywhere.
"""

from __future__ import annotations

import json
from typing import Any

from ...core.canonical_json import canonical_bytes
from ...core.crypto import sha256_hex
from ..base import TrainingSpec
from .base import FinetuneOutput

#: Fraction of the original artifact retained by each quantization method.
_QUANT_RETENTION: dict[str, float] = {"gptq": 0.25, "awq": 0.30, "gguf": 0.50}


def artifact_manifest(spec: TrainingSpec) -> dict[str, Any]:
    """Canonical, run-independent manifest for a spec's artifact (FR-09)."""
    return {
        "artifact_type": "gadziriro.finetune.v1",
        "base_model": spec.base_model,
        "method": spec.method.value,
        "dataset_refs": list(spec.dataset_refs),
        "hyperparams": spec.hyperparams,
    }


def artifact_bytes(spec: TrainingSpec) -> bytes:
    """Deterministic model-artifact bytes derived from ``spec`` (FR-09)."""
    manifest = artifact_manifest(spec)
    fingerprint = sha256_hex(canonical_bytes(manifest))
    artifact = {**manifest, "weights_fingerprint": fingerprint}
    return canonical_bytes(artifact)


def mock_metrics(spec: TrainingSpec) -> dict[str, Any]:
    """Deterministic stand-in training metrics derived from the fingerprint."""
    fingerprint = sha256_hex(artifact_bytes(spec))
    train_loss = round(0.05 + (int(fingerprint[:4], 16) / 0xFFFF) * 0.95, 4)
    eval_accuracy = round(0.70 + (int(fingerprint[4:8], 16) / 0xFFFF) * 0.29, 4)
    return {
        "train_loss": train_loss,
        "eval_accuracy": eval_accuracy,
        "steps": int(spec.hyperparams.get("epochs", 1)) * 100,
    }


def merge_bytes(
    refs: list[str], weights: list[float] | None, blobs: list[bytes]
) -> bytes:
    """Deterministic merged bytes (canonical header + source blobs)."""
    spec = json.dumps(
        {"sources": list(refs), "weights": weights}, sort_keys=True
    ).encode("utf-8")
    return b"GADZMERGE1:" + spec + b":" + b"\x00".join(blobs)


def quantize_bytes(method: str, blob: bytes) -> bytes:
    """Deterministic quantized bytes: a method-specific truncation of ``blob``."""
    retention = _QUANT_RETENTION[method]
    keep = max(1, int(len(blob) * retention))
    return f"GADZQUANT:{method}:".encode("utf-8") + blob[:keep]


def exported_blob(
    model_ref: str, checksum: str, fmt: str, lineage: dict[str, Any]
) -> bytes:
    """Deterministic exported blob: a format header wrapping a canonical payload."""
    header = {
        "gadziriro_export": "v1",
        "format": fmt,
        "model_ref": model_ref,
        "source_checksum": checksum,
    }
    payload = {
        "ref": model_ref,
        "checksum": checksum,
        "lineage": {
            "dataset_refs": list(lineage.get("dataset_refs", ())),
            "code_ref": lineage.get("code_ref", ""),
            "run_id": lineage.get("run_id", ""),
            "hardware": lineage.get("hardware", ""),
        },
    }
    return canonical_bytes(header) + b"\n" + canonical_bytes(payload)


class MockWeightBackend:
    """Default backend: produces deterministic bytes/metrics on CPU."""

    name = "mock"

    def finetune(self, spec: TrainingSpec) -> FinetuneOutput:
        return FinetuneOutput(data=artifact_bytes(spec), metrics=mock_metrics(spec))

    def merge(
        self, *, refs: list[str], weights: list[float] | None, blobs: list[bytes]
    ) -> bytes:
        return merge_bytes(refs, weights, blobs)

    def quantize(self, *, method: str, source_ref: str, blob: bytes) -> bytes:
        return quantize_bytes(method, blob)

    def export(
        self,
        *,
        model_ref: str,
        checksum: str,
        fmt: str,
        lineage: dict[str, Any],
        blob: bytes = b"",
    ) -> bytes:
        return exported_blob(model_ref, checksum, fmt, lineage)
