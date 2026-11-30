"""LLMBrain — shared base for brains driven by a real language model.

Builds a compact JSON-only prompt from the goal and run state, calls the concrete
:meth:`_complete` (localhost model for ``LocalBrain``, egress-gated cloud LLM for
``FrontierBrain``), and parses the reply into a :class:`TrainingPlan` /
:class:`NextAction`. Any failure — unreachable model, non-JSON reply, unknown tool
— falls back to the deterministic :mod:`.mock` heuristic, so a weak or offline
model still produces a valid, converging run instead of crashing the loop.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from ...core.errors import PolicyDenied
from .base import (
    ActionKind,
    BrainAdapter,
    BrainContext,
    NextAction,
    PlanStep,
    ToolName,
    TrainingPlan,
)
from .mock import heuristic_action, heuristic_plan

_TOOLS = ", ".join(t.value for t in ToolName)


def _extract_json(text: str) -> Optional[dict[str, Any]]:
    """Return the first top-level JSON object in ``text``, or None."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
    except (ValueError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


def _plan_prompt(goal: str, ctx: BrainContext) -> str:
    return (
        "You drive a model-training loop. Reply with ONE JSON object only.\n"
        f"Goal: {goal}\n"
        f"Base model: {ctx.base_model}\n"
        f"Target: {ctx.target_metric} >= {ctx.target_value}\n"
        f"Best so far: {ctx.current_ref or 'none'} "
        f"(score {ctx.current_score if ctx.current_score is not None else 'n/a'})\n"
        f"Round: {ctx.round_index}\n"
        f"Datasets: {list(ctx.dataset_refs)}\n"
        f"Notes: {ctx.notes}\n"
        f"Available tools: {_TOOLS}\n"
        'Schema: {"summary": str, "steps": [{"tool": str, "args": object, '
        '"rationale": str}]}\n'
    )


def _action_prompt(goal: str, ctx: BrainContext, last_score: Optional[float]) -> str:
    return (
        "Decide whether to continue the training loop. Reply with ONE JSON object.\n"
        f"Goal: {goal}\n"
        f"Target: {ctx.target_metric} >= {ctx.target_value}\n"
        f"This round score: {last_score if last_score is not None else 'n/a'}\n"
        f"Best before this round: "
        f"{ctx.current_score if ctx.current_score is not None else 'n/a'}\n"
        'Schema: {"kind": one of '
        '["continue","stop_target_hit","stop_no_improvement"], "reason": str}\n'
    )


class LLMBrain(BrainAdapter):
    """Base class; subclasses implement :meth:`_complete`."""

    def _complete(self, prompt: str) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def propose_plan(self, goal: str, ctx: BrainContext) -> TrainingPlan:
        try:
            raw = self._complete(_plan_prompt(goal, ctx))
        except PolicyDenied:
            raise  # egress denial is a hard policy failure, never silently masked
        except Exception:  # noqa: BLE001 - any model/transport error -> safe fallback
            return heuristic_plan(goal, ctx)
        plan = self._parse_plan(raw)
        return plan if plan is not None else heuristic_plan(goal, ctx)

    def critique(
        self, goal: str, ctx: BrainContext, last_score: Optional[float]
    ) -> NextAction:
        try:
            raw = self._complete(_action_prompt(goal, ctx, last_score))
        except PolicyDenied:
            raise
        except Exception:  # noqa: BLE001
            return heuristic_action(goal, ctx, last_score)
        action = self._parse_action(raw)
        return action if action is not None else heuristic_action(goal, ctx, last_score)

    # -- parsing ----------------------------------------------------------
    @staticmethod
    def _parse_plan(raw: str) -> Optional[TrainingPlan]:
        obj = _extract_json(raw)
        if obj is None:
            return None
        steps: list[PlanStep] = []
        for item in obj.get("steps", []):
            if not isinstance(item, dict):
                continue
            try:
                tool = ToolName(item.get("tool", ""))
            except ValueError:
                continue
            args = item.get("args", {})
            steps.append(
                PlanStep(
                    tool=tool,
                    args=args if isinstance(args, dict) else {},
                    rationale=str(item.get("rationale", "")),
                )
            )
        if not steps:
            return None
        return TrainingPlan(steps=tuple(steps), summary=str(obj.get("summary", "")))

    @staticmethod
    def _parse_action(raw: str) -> Optional[NextAction]:
        obj = _extract_json(raw)
        if obj is None:
            return None
        try:
            kind = ActionKind(obj.get("kind", ""))
        except ValueError:
            return None
        return NextAction(kind=kind, reason=str(obj.get("reason", "")))
