"""MockBrain — a deterministic, offline planner/critic.

Used as the default brain (so the whole full-auto loop is testable without a GPU
or any network) and as the safe fallback for the LLM brains when a model's reply
can't be parsed. The heuristic is simple and monotonic: each round it fine-tunes
the base into a new version of one stable output name. Mock eval competence rises
with model version, so the score climbs round over round until it clears the
target — which is exactly what lets the loop converge in tests.
"""

from __future__ import annotations

from typing import Optional

from .base import (
    ActionKind,
    BrainAdapter,
    BrainContext,
    BrainKind,
    NextAction,
    PlanStep,
    ToolName,
    TrainingPlan,
)


def candidate_name(base_model: str, session_id: str = "") -> str:
    """Output name for the trained candidate.

    Scoped by ``session_id`` when given, so each session accrues its own versions
    instead of sharing one global name (gap G5). Empty keeps the legacy name.
    """
    base = base_model.partition("@")[0]
    return f"{base}-{session_id}-trained" if session_id else f"{base}-trained"


def heuristic_plan(goal: str, ctx: BrainContext) -> TrainingPlan:
    """One deterministic round: fine-tune the base into the next candidate version.

    A steering note (``ctx.notes``) is **consumed, not ignored** (gap G4): it
    shapes this round's plan — more training steps plus the note recorded in the
    hyperparams/lineage and surfaced in the plan summary — so an operator's steer
    has a visible, provenance-tracked effect instead of landing on a dead
    transcript.
    """
    out = candidate_name(ctx.base_model, ctx.session_id)
    note = (ctx.notes or "").strip()
    hyperparams: dict = {
        "round": ctx.round_index,
        "steps": 100 * (ctx.round_index + 1),
    }
    rationale = f"fine-tune round {ctx.round_index} toward {ctx.target_metric}"
    summary = f"round {ctx.round_index}: LoRA fine-tune -> {out}"
    if note:
        hyperparams["steps"] *= 2
        hyperparams["steer_note"] = note
        rationale = f"steered ({note}): {rationale}"
        summary = f"round {ctx.round_index}: steered LoRA fine-tune -> {out}"
    step = PlanStep(
        tool=ToolName.FINETUNE,
        args={
            "base_model": ctx.base_model,
            "dataset_refs": list(ctx.dataset_refs),
            "output_name": out,
            "method": "lora",
            "hyperparams": hyperparams,
        },
        rationale=rationale,
    )
    return TrainingPlan(steps=(step,), summary=summary)


def heuristic_action(
    goal: str, ctx: BrainContext, last_score: Optional[float]
) -> NextAction:
    """Stop on target hit or no improvement; otherwise continue."""
    if last_score is not None and last_score >= ctx.target_value:
        return NextAction(
            ActionKind.STOP_TARGET_HIT,
            reason=f"{ctx.target_metric}={last_score:.4f} >= target {ctx.target_value}",
        )
    if (
        ctx.round_index > 0
        and last_score is not None
        and ctx.current_score is not None
        and last_score <= ctx.current_score
    ):
        return NextAction(
            ActionKind.STOP_NO_IMPROVEMENT,
            reason=f"no gain: {last_score:.4f} <= best {ctx.current_score:.4f}",
        )
    return NextAction(ActionKind.CONTINUE, reason="below target, still improving")


class MockBrain(BrainAdapter):
    """Deterministic, network-free brain."""

    kind = BrainKind.MOCK

    def propose_plan(self, goal: str, ctx: BrainContext) -> TrainingPlan:
        return heuristic_plan(goal, ctx)

    def critique(
        self, goal: str, ctx: BrainContext, last_score: Optional[float]
    ) -> NextAction:
        return heuristic_action(goal, ctx, last_score)
