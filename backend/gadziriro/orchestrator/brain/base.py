"""Brain contracts — the abstraction over whatever drives the training loop.

A :class:`BrainAdapter` is the "frontier model": given a goal and the current
state of the run, it proposes a :class:`TrainingPlan` (an ordered list of
:class:`PlanStep` over the tool space) and, after each round's evaluation,
:meth:`critique` decides whether to continue or stop. The concrete brains are
:class:`~gadziriro.orchestrator.brain.mock.MockBrain` (deterministic, offline),
``LocalBrain`` (air-gapped localhost model) and ``FrontierBrain`` (egress-gated
cloud LLM). The loop in :mod:`gadziriro.orchestrator.loop` only ever talks to
this ABC, so swapping brains never touches the loop.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class BrainKind(str, Enum):
    """Which brain backend drives the loop."""

    MOCK = "mock"
    LOCAL = "local"
    FRONTIER = "frontier"


class ToolName(str, Enum):
    """The action space a brain may plan over (see :mod:`..tools`)."""

    FINETUNE = "finetune"
    MERGE = "merge"
    QUANTIZE = "quantize"
    PRUNE = "prune"
    EDIT = "edit"
    EVALUATE = "evaluate"
    COMPARE = "compare"
    DIFF = "diff"
    EXPORT = "export"
    INSPECT = "inspect"


@dataclass(frozen=True)
class PlanStep:
    """One tool invocation the brain wants to run, with its arguments."""

    tool: ToolName
    args: dict[str, Any] = field(default_factory=dict)
    rationale: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool.value,
            "args": dict(self.args),
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class TrainingPlan:
    """An ordered set of steps for a single round of the loop."""

    steps: tuple[PlanStep, ...]
    summary: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"summary": self.summary, "steps": [s.as_dict() for s in self.steps]}


@dataclass(frozen=True)
class BrainContext:
    """Everything the brain needs to plan the next round.

    ``current_ref`` / ``current_score`` describe the best candidate so far;
    ``history`` is a tuple of prior-round summary dicts; ``notes`` carries any
    plain-language steering the user typed mid-run.
    """

    base_model: str
    target_metric: str
    target_value: float
    dataset_refs: tuple[str, ...] = ()
    current_ref: str = ""
    current_score: Optional[float] = None
    round_index: int = 0
    history: tuple[dict[str, Any], ...] = ()
    notes: str = ""
    # Identifies the owning session so candidates are named per-session (gap G5:
    # otherwise every session trains the same output name and the version leaks
    # across sessions). Empty keeps the legacy un-scoped name.
    session_id: str = ""


class ActionKind(str, Enum):
    """The critic's verdict after a round."""

    CONTINUE = "continue"
    STOP_TARGET_HIT = "stop_target_hit"
    STOP_NO_IMPROVEMENT = "stop_no_improvement"
    STOP_BUDGET = "stop_budget"
    ROLLBACK = "rollback"  # auto-rollback mode reverted a regression (gap G6)


@dataclass(frozen=True)
class NextAction:
    """The critic's decision, plus optional hints for the next plan."""

    kind: ActionKind
    reason: str = ""
    adjust: dict[str, Any] = field(default_factory=dict)

    @property
    def should_continue(self) -> bool:
        return self.kind is ActionKind.CONTINUE

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "reason": self.reason,
            "adjust": dict(self.adjust),
        }


class BrainAdapter(abc.ABC):
    """Base class for every brain. Concrete brains set :attr:`kind`."""

    kind: BrainKind

    @abc.abstractmethod
    def propose_plan(self, goal: str, ctx: BrainContext) -> TrainingPlan:
        """Return the ordered steps to run this round toward ``goal``."""

    @abc.abstractmethod
    def critique(
        self, goal: str, ctx: BrainContext, last_score: Optional[float]
    ) -> NextAction:
        """Decide whether to continue after seeing ``last_score`` this round."""
