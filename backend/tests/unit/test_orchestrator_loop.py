"""Unit tests for the full-auto training loop (Orchestrator)."""

from __future__ import annotations

from pathlib import Path

from gadziriro.audit.log import AuditLog
from gadziriro.core.objectstore import LocalObjectStore
from gadziriro.governance.labels import SensitivityLabel
from gadziriro.orchestrator.brain.base import (
    ActionKind,
    BrainAdapter,
    BrainContext,
    BrainKind,
    NextAction,
)
from gadziriro.orchestrator.brain.mock import MockBrain, heuristic_plan
from gadziriro.orchestrator.loop import Orchestrator
from gadziriro.orchestrator.session import (
    Autonomy,
    ObjectStoreSessionStore,
    SessionStatus,
)
from gadziriro.registry.base import LineageRecord
from gadziriro.registry.store import ObjectStoreRegistry
from gadziriro.tracking.store import ObjectStoreTracker


def _build(tmp_path: Path, brain: BrainAdapter | None = None, max_rounds: int = 8):
    store = LocalObjectStore(tmp_path / "store")
    reg = ObjectStoreRegistry(store)
    tracker = ObjectStoreTracker(store)
    audit = AuditLog(path=tmp_path / "audit.jsonl")
    sessions = ObjectStoreSessionStore(store)
    reg.add_dataset("ds", b"d", sensitivity=SensitivityLabel.INTERNAL, source="s")
    reg.add_model("llama", b"W" * 4000, lineage=LineageRecord(dataset_refs=("ds@1",)))
    orch = Orchestrator(
        reg,
        tracker,
        audit,
        brain or MockBrain(),
        sessions,
        object_store=store,
        max_rounds=max_rounds,
    )
    return orch, reg, sessions


def test_full_auto_converges_and_scores_climb(tmp_path: Path) -> None:
    orch, _reg, sessions = _build(tmp_path)
    s = orch.start(
        goal="raise accuracy",
        base_model="llama@1",
        target_value=1.0,
        dataset_refs=["ds@1"],
    )
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.COMPLETED
    assert loaded.best_ref.startswith("llama-trained@")
    assert loaded.best_score is not None
    scores = [r["score"] for r in loaded.rounds if r["score"] is not None]
    # Monotonic competence model -> non-decreasing round scores.
    assert scores == sorted(scores)


def test_target_hit_immediately_completes_in_one_round(tmp_path: Path) -> None:
    orch, _reg, sessions = _build(tmp_path)
    s = orch.start(goal="g", base_model="llama@1", target_value=0.0)
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.COMPLETED
    assert len(loaded.rounds) == 1
    assert loaded.rounds[0]["action"]["kind"] == ActionKind.STOP_TARGET_HIT.value


def test_append_only_base_untouched_and_best_pinned(tmp_path: Path) -> None:
    orch, reg, sessions = _build(tmp_path)
    before = reg.get_model("llama", 1).checksum
    s = orch.start(goal="g", base_model="llama@1", target_value=1.0)
    loaded = sessions.get(s.id)
    # Source base is never mutated (rollback == pin the prior ref).
    assert reg.get_model("llama", 1).checksum == before
    # best_ref points at a real registered candidate version.
    name, _, ver = loaded.best_ref.partition("@")
    assert reg.get_model(name, int(ver)).ref == loaded.best_ref


def test_max_rounds_guardrail_stops_the_loop(tmp_path: Path) -> None:
    class _AlwaysContinue(BrainAdapter):
        kind = BrainKind.MOCK

        def propose_plan(self, goal: str, ctx: BrainContext):
            return heuristic_plan(goal, ctx)

        def critique(self, goal, ctx, last_score):
            return NextAction(ActionKind.CONTINUE)

    orch, _reg, sessions = _build(tmp_path, brain=_AlwaysContinue(), max_rounds=2)
    s = orch.start(goal="g", base_model="llama@1", target_value=2.0)
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.STOPPED
    assert len(loaded.rounds) == 2


def test_propose_only_records_plan_without_executing(tmp_path: Path) -> None:
    orch, reg, sessions = _build(tmp_path)
    s = orch.start(
        goal="g", base_model="llama@1", autonomy=Autonomy.PROPOSE, target_value=1.0
    )
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.RUNNING
    assert len(loaded.rounds) == 1
    assert loaded.rounds[0]["results"] == []
    # No candidate model was trained.
    assert reg.list_model_versions("llama-trained") == []
