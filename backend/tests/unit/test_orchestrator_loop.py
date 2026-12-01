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
from gadziriro.orchestrator.brain.mock import (
    MockBrain,
    heuristic_action,
    heuristic_plan,
)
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
    # G5: candidate is scoped to this session, not a shared global name.
    assert loaded.best_ref.startswith(f"llama-{s.id}-trained@")
    assert loaded.best_score == 1.0
    scores = [r["score"] for r in loaded.rounds if r["score"] is not None]
    # G1: the climb is observable — several rounds, strictly rising to the target.
    assert len(scores) >= 4
    assert scores == sorted(scores)
    assert scores[0] < scores[-1]
    assert scores[-1] == 1.0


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
    # G10: the budget stop is emitted as a verdict clients can read.
    assert loaded.rounds[-1]["action"]["kind"] == ActionKind.STOP_BUDGET.value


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


def test_mid_target_converges_over_multiple_rounds(tmp_path: Path) -> None:
    # G1: a mid target is reached only after the score climbs across rounds.
    orch, _reg, sessions = _build(tmp_path)
    s = orch.start(goal="g", base_model="llama@1", target_value=0.75)
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.COMPLETED
    assert len(loaded.rounds) == 3  # 0.40 -> 0.60 -> 0.80 >= 0.75
    assert loaded.rounds[-1]["action"]["kind"] == ActionKind.STOP_TARGET_HIT.value
    assert loaded.best_score >= 0.75


def test_sessions_are_isolated_no_version_leak(tmp_path: Path) -> None:
    # G5: two sessions train independent, session-scoped candidates.
    orch, _reg, sessions = _build(tmp_path)
    a = orch.start(goal="g", base_model="llama@1", target_value=1.0)
    b = orch.start(goal="g", base_model="llama@1", target_value=1.0)
    la, lb = sessions.get(a.id), sessions.get(b.id)
    assert la.best_ref != lb.best_ref
    assert la.best_ref == f"llama-{a.id}-trained@4"
    assert lb.best_ref == f"llama-{b.id}-trained@4"  # not @8 — no leak


def test_propose_then_approve_runs_the_plan(tmp_path: Path) -> None:
    # G3: a propose-mode session executes once approved.
    orch, reg, sessions = _build(tmp_path)
    s = orch.start(
        goal="g", base_model="llama@1", autonomy=Autonomy.PROPOSE, target_value=1.0
    )
    assert sessions.get(s.id).status is SessionStatus.RUNNING
    approved = orch.approve(s.id)
    loaded = sessions.get(approved.id)
    assert loaded.status is SessionStatus.COMPLETED
    assert loaded.best_ref == f"llama-{s.id}-trained@4"
    name, _, ver = loaded.best_ref.partition("@")
    assert reg.get_model(name, int(ver)).ref == loaded.best_ref


def test_no_scoreable_candidate_stops_early(tmp_path: Path) -> None:
    # G9: a plan of only non-producing steps can't burn the whole budget.
    from gadziriro.orchestrator.brain.base import PlanStep, ToolName, TrainingPlan

    class _InspectOnly(BrainAdapter):
        kind = BrainKind.MOCK

        def propose_plan(self, goal: str, ctx: BrainContext) -> TrainingPlan:
            step = PlanStep(ToolName.INSPECT, {"ref": ctx.base_model})
            return TrainingPlan(steps=(step,), summary="inspect only")

        def critique(self, goal, ctx, last_score):
            return NextAction(ActionKind.CONTINUE)

    orch, _reg, sessions = _build(tmp_path, brain=_InspectOnly(), max_rounds=8)
    s = orch.start(goal="g", base_model="llama@1", target_value=1.0)
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.STOPPED
    assert len(loaded.rounds) == 2  # stopped after 2 no-score rounds, not 8
    assert all(r["score"] is None for r in loaded.rounds)
    assert loaded.rounds[-1]["action"]["kind"] == ActionKind.STOP_NO_IMPROVEMENT.value


def test_custom_eval_suite_drives_scoring(tmp_path: Path) -> None:
    # G2: the session's own suite is what the loop scores against. An all-easy
    # suite scores 1.0 at v1, so target 1.0 is hit at round 0 (vs 4 rounds on the
    # built-in climbing suite) — proof the custom suite, not the default, decides.
    orch, _reg, sessions = _build(tmp_path)
    s = orch.start(
        goal="g",
        base_model="llama@1",
        target_value=1.0,
        eval_prompts=["capital of France", "2 + 2"],  # both always correct
    )
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.COMPLETED
    assert len(loaded.rounds) == 1
    assert loaded.rounds[0]["score"] == 1.0
    assert loaded.rounds[0]["action"]["kind"] == ActionKind.STOP_TARGET_HIT.value


def test_steering_message_resumes_a_finished_session(tmp_path: Path) -> None:
    # G4: a steer on a finished full-auto session re-opens it and runs more rounds,
    # instead of being appended to a dead transcript.
    orch, _reg, sessions = _build(tmp_path)
    s = orch.start(goal="g", base_model="llama@1", target_value=1.0)
    before = len(sessions.get(s.id).rounds)
    assert sessions.get(s.id).status is SessionStatus.COMPLETED

    orch.message(s.id, "try a different approach")
    loaded = sessions.get(s.id)
    assert len(loaded.rounds) > before  # it actually ran more rounds
    assert loaded.status in (SessionStatus.COMPLETED, SessionStatus.STOPPED)
    assert any(m["text"] == "try a different approach" for m in loaded.messages)


def test_steering_does_not_resume_propose_session(tmp_path: Path) -> None:
    # Propose mode uses approve(), not message(); a message must not run it.
    orch, reg, sessions = _build(tmp_path)
    s = orch.start(
        goal="g", base_model="llama@1", autonomy=Autonomy.PROPOSE, target_value=1.0
    )
    orch.message(s.id, "please run")
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.RUNNING
    assert len(loaded.rounds) == 1  # still only the await_approval round


class _FinetuneThenPrune(BrainAdapter):
    """Round 0 fine-tunes (a good candidate); later rounds prune it aggressively
    (a real regression, now that G7 makes a destructive op lose accuracy)."""

    kind = BrainKind.MOCK

    def propose_plan(self, goal: str, ctx: BrainContext):
        from gadziriro.orchestrator.brain.base import PlanStep, ToolName, TrainingPlan

        if ctx.round_index == 0:
            return heuristic_plan(goal, ctx)
        step = PlanStep(
            ToolName.PRUNE,
            {
                "ref": ctx.current_ref,
                "sparsity": 0.9,
                "out_name": f"pruned-{ctx.round_index}",
            },
        )
        return TrainingPlan(steps=(step,), summary="aggressive prune")

    def critique(self, goal, ctx, last_score):
        return heuristic_action(goal, ctx, last_score)


def test_auto_rollback_reverts_on_regression(tmp_path: Path) -> None:
    # G6: in auto-rollback mode a regression is explicitly rolled back — the run
    # stops with a ROLLBACK verdict and the prior best stays pinned (append-only,
    # so nothing was mutated). Observable only because G7 lets a prune regress.
    orch, _reg, sessions = _build(tmp_path, brain=_FinetuneThenPrune())
    s = orch.start(
        goal="g",
        base_model="llama@1",
        target_value=1.0,
        autonomy=Autonomy.AUTO_ROLLBACK,
    )
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.STOPPED
    assert loaded.rounds[-1]["action"]["kind"] == ActionKind.ROLLBACK.value
    assert loaded.best_ref == f"llama-{s.id}-trained@1"  # round-0 fine-tune kept
    assert loaded.best_score == 0.4  # the regressing prune was NOT adopted


def test_full_auto_does_not_roll_back_a_regression(tmp_path: Path) -> None:
    # G6 contrast: full-auto on the SAME regression never emits ROLLBACK — it
    # just stops on no-improvement with the pin left where it was.
    orch, _reg, sessions = _build(tmp_path, brain=_FinetuneThenPrune())
    s = orch.start(goal="g", base_model="llama@1", target_value=1.0)  # FULL_AUTO
    loaded = sessions.get(s.id)
    assert loaded.rounds[-1]["action"]["kind"] == ActionKind.STOP_NO_IMPROVEMENT.value
    assert all(r["action"]["kind"] != ActionKind.ROLLBACK.value for r in loaded.rounds)
    assert loaded.best_ref == f"llama-{s.id}-trained@1"


def test_steering_note_shapes_the_resumed_plan(tmp_path: Path) -> None:
    # G4: a steer is consumed, not ignored — the resumed round's plan is marked
    # steered and carries the note into the fine-tune hyperparams (provenance).
    orch, _reg, sessions = _build(tmp_path)
    s = orch.start(goal="g", base_model="llama@1", target_value=1.0)
    before = len(sessions.get(s.id).rounds)

    orch.message(s.id, "focus on math prompts")
    loaded = sessions.get(s.id)
    resumed = loaded.rounds[before:]
    steered = [r for r in resumed if "steered" in r["plan"]["summary"]]
    assert steered
    first = steered[0]
    ft = first["plan"]["steps"][0]
    assert "focus on math prompts" in ft["rationale"]
    assert ft["args"]["hyperparams"]["steer_note"] == "focus on math prompts"


def test_unreachable_target_runs_until_plateau(tmp_path: Path) -> None:
    # G11: an unreachable target no longer dead-stops at round 1 — it climbs the
    # suite then stops on no-improvement at the plateau (a usable multi-round run).
    orch, _reg, sessions = _build(tmp_path)
    s = orch.start(goal="g", base_model="llama@1", target_value=1.5)
    loaded = sessions.get(s.id)
    assert loaded.status is SessionStatus.STOPPED
    assert len(loaded.rounds) >= 5  # 0.4->0.6->0.8->1.0 then a plateau round
    assert loaded.rounds[-1]["action"]["kind"] == ActionKind.STOP_NO_IMPROVEMENT.value
    assert loaded.best_score == 1.0
