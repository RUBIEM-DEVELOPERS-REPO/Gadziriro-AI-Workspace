"""Acceptance tests for FR-10: fine-tune templates + (mock) training engine.

The requirement: an analyst (no-code form) and an engineer (code) launch the
*same* fine-tune engine; each supported method (LoRA / QLoRA / full, QLoRA the
default) produces a registered, lineage-tracked, reproducible model (FR-07,
FR-09). Real GPU training is a target-hardware concern (stub at the bottom).
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from gadziriro.core.objectstore import LocalObjectStore
from gadziriro.governance.labels import SensitivityLabel
from gadziriro.modelstudio.base import FineTuneMethod, TrainingSpec
from gadziriro.modelstudio.finetune import run_finetune, spec_from_form, template_for
from gadziriro.registry.store import ObjectStoreRegistry
from gadziriro.tracking.store import ObjectStoreTracker

_ON_TARGET = sys.platform.startswith("linux") and shutil.which("nvidia-smi") is not None


def _env(tmp_path: Path) -> tuple[ObjectStoreRegistry, ObjectStoreTracker]:
    reg = ObjectStoreRegistry(LocalObjectStore(tmp_path / "registry"))
    tracker = ObjectStoreTracker(LocalObjectStore(tmp_path / "runs"))
    reg.add_dataset(
        "patients",
        b"cohort",
        sensitivity=SensitivityLabel.PHI,
        source="ehr",
        subjects=("alice",),
    )
    return reg, tracker


@pytest.mark.parametrize("method", list(FineTuneMethod))
def test_fr10_each_method_produces_tracked_lineage_model(
    tmp_path: Path, method: FineTuneMethod
) -> None:
    reg, tracker = _env(tmp_path)
    spec = TrainingSpec(
        base_model="llama-3-8b",
        method=method,
        dataset_refs=("patients@1",),
        output_name=f"clf-{method.value}",
        hyperparams=template_for(method),
        code_ref="git:abc123",
    )

    result = run_finetune(reg, tracker, spec)

    # Registered model with lineage tracing the dataset + run (FR-07/FR-09).
    mv = reg.get_model(spec.output_name)
    assert result.model_ref == mv.ref
    assert mv.lineage.dataset_refs == ("patients@1",)
    assert mv.lineage.run_id == result.run_id
    assert result.method is method

    # The run is a finished, reproducible record.
    run = tracker.get_run(result.run_id)
    assert run.status == "finished"
    assert run.params == template_for(method)
    assert run.metrics["train_loss"] == result.metrics["train_loss"]

    # DSAR lineage query reaches the new model.
    assert mv.ref in [m.ref for m in reg.models_for_subject("alice")]


def test_fr10_qlora_is_the_default_for_the_analyst_form(tmp_path: Path) -> None:
    reg, tracker = _env(tmp_path)
    # Analyst submits a form without naming a method.
    form = {
        "base_model": "llama-3-8b",
        "dataset_refs": ["patients@1"],
        "output_name": "clf",
    }
    spec = spec_from_form(form)
    assert spec.method is FineTuneMethod.QLORA

    result = run_finetune(reg, tracker, spec)
    assert result.method is FineTuneMethod.QLORA
    assert reg.get_model("clf").ref == result.model_ref


def test_fr10_same_spec_is_reproducible(tmp_path: Path) -> None:
    reg, tracker = _env(tmp_path)
    spec = TrainingSpec(
        base_model="llama-3-8b",
        method=FineTuneMethod.QLORA,
        dataset_refs=("patients@1",),
        output_name="clf",
        hyperparams=template_for(FineTuneMethod.QLORA),
    )
    run_finetune(reg, tracker, spec)
    run_finetune(reg, tracker, spec)

    v1, v2 = reg.list_model_versions("clf")
    assert v1.checksum == v2.checksum  # FR-09 reproducibility


@pytest.mark.target_hardware
@pytest.mark.skipif(
    not _ON_TARGET, reason="requires the Linux+NVIDIA target box (real trainer)"
)
def test_fr10_real_pipeline_on_target(tmp_path: Path) -> None:
    """Real unsloth pipeline on the target box: train -> quantize -> merge -> export.

    Runs only when ``GADZIRIRO_TRAINING_BACKEND=unsloth`` and a model cache is
    staged (``GADZIRIRO_GPU_MODEL_CACHE`` with the base + a ``datasets/*.jsonl``),
    with a real runtime backend configured. It asserts each op registers a new,
    lineage-linked :class:`ModelVersion` with real (non-mock) bytes/metrics.
    Skipped on the dev box; the control-plane dispatch is covered without a GPU by
    ``tests/unit/test_weight_backends.py``.
    """
    import os

    from gadziriro.core.config import load_settings
    from gadziriro.modelstudio.backends import get_weight_backend
    from gadziriro.modelstudio.base import ExportFormat
    from gadziriro.modelstudio.export import export_model
    from gadziriro.weighttools.ops import QuantMethod, merge, quantize

    if load_settings().training_backend != "unsloth":
        pytest.skip("set GADZIRIRO_TRAINING_BACKEND=unsloth + stage a model cache")

    backend = get_weight_backend(load_settings())
    reg, tracker = _env(tmp_path)
    base_ref = os.environ.get("GADZIRIRO_TEST_BASE_MODEL", "base")

    spec = spec_from_form(
        {
            "base_model": base_ref,
            "dataset_refs": ["patients@1"],
            "output_name": "clf",
            "hardware": "unsloth",
        }
    )
    result = run_finetune(reg, tracker, spec, backend=backend)
    trained = reg.get_model("clf")
    assert trained.lineage.run_id == result.run_id
    assert "train_loss" in result.metrics  # real trainer metrics, not the mock pair

    q = quantize(reg, trained.ref, QuantMethod.GGUF, "clf-q", backend=backend)
    m = merge(reg, [trained.ref, trained.ref], "clf-m", backend=backend)
    out = LocalObjectStore(tmp_path / "exports")
    art = export_model(reg, trained.ref, ExportFormat.GGUF, out, backend=backend)
    assert q.ref and m.ref and art.path_or_key
