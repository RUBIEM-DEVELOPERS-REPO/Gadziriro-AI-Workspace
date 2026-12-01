"""GPU weight-op backend: dispatches real training/export to a worker.

This backend runs on the **sealed CPU control plane** and imports **no** ML
library (no unsloth, no torch). For each op it stages inputs to a shared job
directory, launches ``python -m gadziriro_worker <op>`` on a GPU node through the
:class:`~gadziriro.runtime.base.RuntimeAdapter`, and reads the produced
``artifact.bin`` (+ ``metrics.json`` for fine-tune) back.

Seal: every dispatched :class:`JobSpec` sets ``allow_egress=False`` and the worker
is told to load base models from the air-gapped local cache only
(``HF_HUB_OFFLINE``/``TRANSFORMERS_OFFLINE``). Base models and datasets are staged
on the GPU node out-of-band; the control plane never downloads anything.

The heavy work lives in the separate ``worker/`` package (its own environment); the
GPU path is exercised by the target-hardware acceptance test, while unit tests fake
``runtime.run_job`` to cover the dispatch/contract without a GPU.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from ...core.config import Settings
from ...core.errors import GadziriroError
from ...runtime.base import JobSpec, JobStatus
from ..base import TrainingSpec
from .base import FinetuneOutput

#: Rough GPU memory ask per op (MB). The scheduler may grant more.
_GPU_MEMORY_MB = 24000

#: Mount point for the shared job directory inside the worker container.
_WORKER_JOB_MOUNT = "/job"


class UnslothWeightBackend:
    """Real weight ops, executed on a GPU worker via the runtime adapter."""

    name = "unsloth"

    def __init__(self, settings: Settings, runtime: Any) -> None:
        self._settings = settings
        self._runtime = runtime

    # -- job plumbing ------------------------------------------------------- #
    def _job_root(self, op: str) -> tuple[str, Path, Path, Path]:
        job_id = f"{op}-{uuid.uuid4().hex[:12]}"
        root = self._settings.data_dir / "jobs" / job_id
        in_dir, out_dir = root / "in", root / "out"
        in_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)
        return job_id, root, in_dir, out_dir

    def _dispatch(
        self, op: str, spec: dict[str, Any], inputs: dict[str, bytes]
    ) -> tuple[bytes, dict[str, Any]]:
        job_id, root, in_dir, out_dir = self._job_root(op)
        (in_dir / "spec.json").write_text(json.dumps(spec, sort_keys=True))
        for name, data in inputs.items():
            (in_dir / name).write_bytes(data)

        gpu = self._runtime.allocate_gpu(memory_mb=_GPU_MEMORY_MB, whole_device=True)
        job = JobSpec(
            job_id=job_id,
            command=[
                "python",
                "-m",
                "gadziriro_worker",
                op,
                "--job-dir",
                _WORKER_JOB_MOUNT,
            ],
            gpu=gpu,
            allow_egress=False,  # the seal: the worker never reaches the network
            env={
                "GADZ_JOB_DIR": str(root),
                "GADZ_MODEL_CACHE": str(self._settings.gpu_model_cache),
                "HF_HUB_OFFLINE": "1",
                "TRANSFORMERS_OFFLINE": "1",
            },
        )
        status = self._runtime.run_job(job)
        if status != JobStatus.SUCCEEDED:
            raise GadziriroError(f"worker job {op!r} did not succeed: {status}")

        artifact_path = out_dir / "artifact.bin"
        if not artifact_path.exists():
            raise GadziriroError(f"worker job {op!r} produced no artifact")
        data = artifact_path.read_bytes()
        metrics_path = out_dir / "metrics.json"
        metrics = json.loads(metrics_path.read_text()) if metrics_path.exists() else {}
        return data, metrics

    # -- WeightBackend surface --------------------------------------------- #
    def finetune(self, spec: TrainingSpec) -> FinetuneOutput:
        data, metrics = self._dispatch(
            "finetune",
            {
                "base_model": spec.base_model,
                "method": spec.method.value,
                "dataset_refs": list(spec.dataset_refs),
                "hyperparams": spec.hyperparams,
                "output_name": spec.output_name,
            },
            inputs={},  # datasets + base model are pre-staged on the GPU node
        )
        return FinetuneOutput(data=data, metrics=metrics)

    def merge(
        self, *, refs: list[str], weights: list[float] | None, blobs: list[bytes]
    ) -> bytes:
        data, _ = self._dispatch(
            "merge",
            {"refs": list(refs), "weights": weights},
            inputs={f"source_{i}.bin": b for i, b in enumerate(blobs)},
        )
        return data

    def quantize(self, *, method: str, source_ref: str, blob: bytes) -> bytes:
        data, _ = self._dispatch(
            "quantize",
            {"method": method, "source_ref": source_ref},
            inputs={"source.bin": blob},
        )
        return data

    def export(
        self,
        *,
        model_ref: str,
        checksum: str,
        fmt: str,
        lineage: dict[str, Any],
        blob: bytes,
    ) -> bytes:
        data, _ = self._dispatch(
            "export",
            {"model_ref": model_ref, "checksum": checksum, "fmt": fmt},
            inputs={"source.bin": blob},
        )
        return data
