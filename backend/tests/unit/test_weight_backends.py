"""Weight-backend seam: factory selection, unsloth dispatch, and the import seal."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from gadziriro.core.config import Settings
from gadziriro.core.errors import GadziriroError
from gadziriro.modelstudio.backends import MockWeightBackend, get_weight_backend
from gadziriro.modelstudio.backends.unsloth import UnslothWeightBackend
from gadziriro.modelstudio.base import FineTuneMethod, TrainingSpec
from gadziriro.runtime.base import GpuAllocation, JobSpec, JobStatus


def _spec() -> TrainingSpec:
    return TrainingSpec(
        base_model="llama@1",
        method=FineTuneMethod.QLORA,
        dataset_refs=("demo@1",),
        output_name="llama-trained",
        hyperparams={"epochs": 2, "lora_r": 16},
    )


# -- factory ----------------------------------------------------------------- #
def test_factory_defaults_to_mock(tmp_path: Path) -> None:
    backend = get_weight_backend(Settings(data_dir=tmp_path))
    assert isinstance(backend, MockWeightBackend)
    assert backend.name == "mock"


def test_factory_unknown_raises(tmp_path: Path) -> None:
    with pytest.raises(GadziriroError):
        get_weight_backend(Settings(data_dir=tmp_path, training_backend="nope"))


def test_mock_finetune_is_deterministic(tmp_path: Path) -> None:
    backend = MockWeightBackend()
    a, b = backend.finetune(_spec()), backend.finetune(_spec())
    assert a.data == b.data
    assert set(a.metrics) == {"train_loss", "eval_accuracy", "steps"}


# -- unsloth dispatch (no GPU: fake the runtime) ----------------------------- #
class _FakeRuntime:
    """Records the dispatched JobSpec and simulates a successful worker."""

    def __init__(self, *, status=JobStatus.SUCCEEDED, write=True) -> None:
        self.status = status
        self.write = write
        self.jobs: list[JobSpec] = []

    def allocate_gpu(self, memory_mb: int, whole_device: bool = True) -> GpuAllocation:
        return GpuAllocation(
            gpu_ids=(0,), memory_mb=memory_mb, whole_device=whole_device
        )

    def run_job(self, spec: JobSpec) -> JobStatus:
        self.jobs.append(spec)
        if self.write and self.status == JobStatus.SUCCEEDED:
            out = Path(spec.env["GADZ_JOB_DIR"]) / "out"
            out.mkdir(parents=True, exist_ok=True)
            (out / "artifact.bin").write_bytes(b"REAL-WEIGHTS")
            (out / "metrics.json").write_text(
                json.dumps({"train_loss": 0.3, "steps": 200})
            )
        return self.status


def _backend(tmp_path: Path, runtime: _FakeRuntime) -> UnslothWeightBackend:
    return UnslothWeightBackend(
        Settings(data_dir=tmp_path, training_backend="unsloth"), runtime
    )


def test_unsloth_finetune_reads_worker_output(tmp_path: Path) -> None:
    rt = _FakeRuntime()
    out = _backend(tmp_path, rt).finetune(_spec())
    assert out.data == b"REAL-WEIGHTS"
    assert out.metrics == {"train_loss": 0.3, "steps": 200}


def test_unsloth_jobspec_is_sealed_and_offline(tmp_path: Path) -> None:
    rt = _FakeRuntime()
    _backend(tmp_path, rt).finetune(_spec())
    job = rt.jobs[-1]
    assert job.allow_egress is False  # the seal
    assert job.env["HF_HUB_OFFLINE"] == "1"
    assert job.env["TRANSFORMERS_OFFLINE"] == "1"
    assert job.command[:3] == ["python", "-m", "gadziriro_worker"]
    assert job.command[3] == "finetune"
    # spec.json was staged for the worker
    spec = json.loads((Path(job.env["GADZ_JOB_DIR"]) / "in" / "spec.json").read_text())
    assert spec["base_model"] == "llama@1" and spec["method"] == "qlora"


def test_unsloth_merge_stages_source_blobs(tmp_path: Path) -> None:
    rt = _FakeRuntime()
    _backend(tmp_path, rt).merge(
        refs=["a@1", "b@1"], weights=None, blobs=[b"AAA", b"BBB"]
    )
    in_dir = Path(rt.jobs[-1].env["GADZ_JOB_DIR"]) / "in"
    assert (in_dir / "source_0.bin").read_bytes() == b"AAA"
    assert (in_dir / "source_1.bin").read_bytes() == b"BBB"


def test_unsloth_failed_job_raises(tmp_path: Path) -> None:
    rt = _FakeRuntime(status=JobStatus.FAILED, write=False)
    with pytest.raises(GadziriroError):
        _backend(tmp_path, rt).finetune(_spec())


def test_unsloth_missing_artifact_raises(tmp_path: Path) -> None:
    rt = _FakeRuntime(write=False)  # succeeds but writes nothing
    with pytest.raises(GadziriroError):
        _backend(tmp_path, rt).quantize(method="gguf", source_ref="x@1", blob=b"Z")


# -- the import seal --------------------------------------------------------- #
def test_control_plane_never_imports_ml_libs() -> None:
    """No module under gadziriro/ may import unsloth or torch (seal + CPU-only)."""
    pkg = Path(__file__).resolve().parents[2] / "gadziriro"
    pattern = re.compile(r"^\s*(?:import|from)\s+(?:torch|unsloth)\b", re.MULTILINE)
    offenders = [
        str(p.relative_to(pkg))
        for p in pkg.rglob("*.py")
        if pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == [], f"control plane imports ML libs: {offenders}"
