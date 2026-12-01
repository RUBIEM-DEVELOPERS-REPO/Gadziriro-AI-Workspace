"""Unit tests for the orchestrator tool layer (ToolExecutor)."""

from __future__ import annotations

import json
from pathlib import Path

from gadziriro.audit.log import AuditLog
from gadziriro.core.objectstore import LocalObjectStore
from gadziriro.governance.labels import SensitivityLabel
from gadziriro.orchestrator.brain.base import PlanStep, ToolName
from gadziriro.orchestrator.tools import ToolExecutor
from gadziriro.registry.base import LineageRecord
from gadziriro.registry.store import ObjectStoreRegistry
from gadziriro.tracking.store import ObjectStoreTracker


def _audit_records(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _executor(tmp_path: Path) -> tuple[ToolExecutor, ObjectStoreRegistry, Path]:
    store = LocalObjectStore(tmp_path / "store")
    reg = ObjectStoreRegistry(store)
    tracker = ObjectStoreTracker(store)
    audit_path = tmp_path / "audit.jsonl"
    audit = AuditLog(path=audit_path)
    reg.add_dataset("ds", b"d", sensitivity=SensitivityLabel.INTERNAL, source="s")
    reg.add_model("base", b"W" * 2000, lineage=LineageRecord(dataset_refs=("ds@1",)))
    ex = ToolExecutor(reg, tracker, audit, object_store=store)
    return ex, reg, audit_path


def test_finetune_tool_produces_model_and_score(tmp_path: Path) -> None:
    ex, _reg, audit_path = _executor(tmp_path)
    res = ex.run(
        PlanStep(
            ToolName.FINETUNE,
            {
                "base_model": "base@1",
                "dataset_refs": ["ds@1"],
                "output_name": "tuned",
                "method": "lora",
            },
        )
    )
    assert res.ok
    assert res.model_ref.startswith("tuned@")
    assert res.score is not None
    assert 0.0 <= res.score <= 1.0  # G8: the harness score (0..1), not a stray metric
    # Audited as an orchestrator action.
    assert any(
        e["action"] == "orchestrator.finetune" for e in _audit_records(audit_path)
    )


def test_finetune_score_matches_a_separate_evaluate(tmp_path: Path) -> None:
    # G8: one authoritative score — the finetune tool's score equals a direct
    # EVALUATE of the produced model (no second, unrelated accuracy number).
    ex, _reg, _ = _executor(tmp_path)
    ft = ex.run(
        PlanStep(
            ToolName.FINETUNE,
            {
                "base_model": "base@1",
                "dataset_refs": ["ds@1"],
                "output_name": "tuned",
                "method": "lora",
            },
        )
    )
    ev = ex.run(PlanStep(ToolName.EVALUATE, {"ref": ft.model_ref}))
    assert ft.score == ev.score


def test_edit_tool_round_trips(tmp_path: Path) -> None:
    ex, reg, _audit_path = _executor(tmp_path)
    res = ex.run(
        PlanStep(
            ToolName.EDIT,
            {
                "ref": "base@1",
                "out_name": "edited",
                "edits": [{"subject": "s", "relation": "r", "target": "t"}],
            },
        )
    )
    assert res.ok
    assert reg.get_model("edited", 1).lineage.params["op"] == "edit"


def test_evaluate_tool_returns_score(tmp_path: Path) -> None:
    ex, _reg, _audit_path = _executor(tmp_path)
    res = ex.run(PlanStep(ToolName.EVALUATE, {"ref": "base@1"}))
    assert res.ok
    assert 0.0 <= res.score <= 1.0


def test_inspect_tool_returns_summary(tmp_path: Path) -> None:
    ex, _reg, _audit_path = _executor(tmp_path)
    res = ex.run(PlanStep(ToolName.INSPECT, {"ref": "base@1"}))
    assert res.ok
    assert res.data["param_count"] > 0


def test_tool_failure_is_captured_not_raised(tmp_path: Path) -> None:
    ex, _reg, audit_path = _executor(tmp_path)
    res = ex.run(PlanStep(ToolName.INSPECT, {"ref": "ghost@9"}))
    assert not res.ok
    # A failed op is still audited, at warn level.
    assert any(
        e["action"] == "orchestrator.inspect" and e["level"] == "warn"
        for e in _audit_records(audit_path)
    )


def test_export_without_store_fails_cleanly(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path / "store")
    reg = ObjectStoreRegistry(store)
    tracker = ObjectStoreTracker(store)
    audit = AuditLog(path=tmp_path / "audit.jsonl")
    reg.add_model("base", b"W" * 100, lineage=LineageRecord(dataset_refs=()))
    ex = ToolExecutor(reg, tracker, audit)  # no object_store
    res = ex.run(PlanStep(ToolName.EXPORT, {"model_ref": "base@1"}))
    assert not res.ok
