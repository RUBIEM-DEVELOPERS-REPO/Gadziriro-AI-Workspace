"""The full-auto training loop — plan -> act -> eval -> critique -> repeat.

The :class:`Orchestrator` ties a brain
(:class:`~gadziriro.orchestrator.brain.base.BrainAdapter`) to the
:class:`~gadziriro.orchestrator.tools.ToolExecutor` and drives rounds until the
target metric is met or a guardrail stops it (max rounds, no improvement).

Safety is structural, not bolted on: every weight op registers a NEW model version
(append-only), so the loop simply keeps ``best_ref`` pinned to the best-scoring
version and never adopts a regression — "auto-rollback" is just not moving the pin.
Each round's plan, every tool result and the resulting score are written to the
session transcript so the chat UI can render live progress.
"""

from __future__ import annotations

from typing import Optional

from ..audit.base import AuditSink
from ..core.objectstore import ObjectStore
from ..registry.store import ObjectStoreRegistry
from ..tracking.store import ObjectStoreTracker
from .brain.base import BrainAdapter, BrainContext, PlanStep, ToolName
from .session import (
    Autonomy,
    ObjectStoreSessionStore,
    OrchestratorSession,
    RoundRecord,
    SessionStatus,
)
from .tools import ToolExecutor, ToolResult

# Tools that produce a new candidate model version worth scoring.
_PRODUCING = {
    ToolName.FINETUNE,
    ToolName.MERGE,
    ToolName.QUANTIZE,
    ToolName.PRUNE,
    ToolName.EDIT,
}


class Orchestrator:
    """Runs chat-driven, full-auto weight-training sessions."""

    def __init__(
        self,
        registry: ObjectStoreRegistry,
        tracker: ObjectStoreTracker,
        audit: AuditSink,
        brain: BrainAdapter,
        sessions: ObjectStoreSessionStore,
        *,
        object_store: Optional[ObjectStore] = None,
        actor: str = "orchestrator",
        max_rounds: int = 8,
    ) -> None:
        self.executor = ToolExecutor(
            registry, tracker, audit, actor=actor, object_store=object_store
        )
        self.brain = brain
        self.sessions = sessions
        self.max_rounds = max_rounds

    # -- public -----------------------------------------------------------
    def start(
        self,
        *,
        goal: str,
        base_model: str,
        target_metric: str = "eval_accuracy",
        target_value: float = 0.9,
        autonomy: Autonomy = Autonomy.FULL_AUTO,
        brain_kind: str = "",
        dataset_refs: Optional[list[str]] = None,
    ) -> OrchestratorSession:
        """Create a session and, for full-auto, run it to completion."""
        session = self.sessions.create(
            goal=goal,
            base_model=base_model,
            target_metric=target_metric,
            target_value=target_value,
            autonomy=autonomy,
            brain_kind=brain_kind or self.brain.kind.value,
            dataset_refs=dataset_refs,
        )
        session.add_message("user", goal)
        session.status = SessionStatus.RUNNING
        self.sessions.save(session)

        if autonomy is Autonomy.PROPOSE:
            self._propose_only(session)
        else:
            self._run(session)
        return session

    def message(self, session_id: str, text: str) -> OrchestratorSession:
        """Add a steering message and, if not finished, continue the loop."""
        session = self.sessions.get(session_id)
        session.add_message("user", text)
        self.sessions.save(session)
        if session.status is SessionStatus.RUNNING and session.autonomy is not (
            Autonomy.PROPOSE
        ):
            self._run(session, notes=text)
        return session

    # -- internals --------------------------------------------------------
    def _propose_only(self, session: OrchestratorSession) -> None:
        ctx = self._context(session, notes="")
        plan = self.brain.propose_plan(session.goal, ctx)
        session.add_message(
            "agent", f"Proposed plan (awaiting approval): {plan.summary}"
        )
        session.add_round(
            RoundRecord(
                index=len(session.rounds),
                plan=plan.as_dict(),
                results=[],
                score=None,
                best_ref=session.best_ref,
                action={"kind": "await_approval"},
            )
        )
        self.sessions.save(session)

    def _run(self, session: OrchestratorSession, notes: str = "") -> None:
        while len(session.rounds) < self.max_rounds:
            ctx = self._context(session, notes=notes)
            plan = self.brain.propose_plan(session.goal, ctx)
            results = [self.executor.run(step) for step in plan.steps]
            candidate = self._candidate_ref(results)
            score = self._score(candidate) if candidate else None

            action = self.brain.critique(session.goal, ctx, score)

            improved = score is not None and (
                session.best_score is None or score > session.best_score
            )
            if improved:
                session.best_score = score
                session.best_ref = candidate  # type: ignore[assignment]

            session.add_round(
                RoundRecord(
                    index=len(session.rounds),
                    plan=plan.as_dict(),
                    results=[r.as_dict() for r in results],
                    score=score,
                    best_ref=session.best_ref,
                    action=action.as_dict(),
                )
            )
            session.add_message(
                "agent",
                f"Round {len(session.rounds) - 1}: {plan.summary} -> "
                f"score {score if score is not None else 'n/a'} "
                f"(best {session.best_ref or 'none'}); {action.reason}",
            )
            self.sessions.save(session)
            notes = ""  # steering applies only to the first round after a message

            if not action.should_continue:
                session.status = SessionStatus.COMPLETED
                self.sessions.save(session)
                return

        # Ran out of rounds without the critic stopping -> guardrail stop.
        session.status = SessionStatus.STOPPED
        session.add_message(
            "agent",
            f"Stopped at the {self.max_rounds}-round budget; "
            f"best {session.best_ref or 'none'} score {session.best_score}.",
        )
        self.sessions.save(session)

    def _context(self, session: OrchestratorSession, *, notes: str) -> BrainContext:
        return BrainContext(
            base_model=session.base_model,
            target_metric=session.target_metric,
            target_value=session.target_value,
            dataset_refs=tuple(session.dataset_refs),
            current_ref=session.best_ref,
            current_score=session.best_score,
            round_index=len(session.rounds),
            history=tuple(session.rounds),
            notes=notes,
        )

    @staticmethod
    def _candidate_ref(results: list[ToolResult]) -> Optional[str]:
        """The newest model a producing step registered this round, if any."""
        for res in reversed(results):
            if res.ok and res.model_ref and res.tool in {t.value for t in _PRODUCING}:
                return res.model_ref
        return None

    def _score(self, ref: str) -> Optional[float]:
        res = self.executor.run(PlanStep(ToolName.EVALUATE, {"ref": ref}))
        return res.score if res.ok else None
