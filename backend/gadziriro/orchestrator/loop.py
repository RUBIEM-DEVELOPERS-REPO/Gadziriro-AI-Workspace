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
from ..core.errors import GadziriroError
from ..core.objectstore import ObjectStore
from ..registry.store import ObjectStoreRegistry
from ..tracking.store import ObjectStoreTracker
from .brain.base import (
    ActionKind,
    BrainAdapter,
    BrainContext,
    NextAction,
    PlanStep,
    ToolName,
)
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
        eval_prompts: Optional[list[str]] = None,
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
            eval_prompts=eval_prompts,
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
        """Add a steering message and run more rounds with it (gap G4).

        A full-auto run finishes synchronously, so by the time an operator can post
        a steer the session is already COMPLETED/STOPPED. Rather than append the
        text to a dead transcript, re-open a finished (non-propose) session and run
        further rounds with the note as guidance. A propose-mode session uses
        :meth:`approve` instead.
        """
        session = self.sessions.get(session_id)
        session.add_message("user", text)
        self.sessions.save(session)
        if session.autonomy is Autonomy.PROPOSE:
            return session
        if session.status in (
            SessionStatus.RUNNING,
            SessionStatus.COMPLETED,
            SessionStatus.STOPPED,
        ):
            session.status = SessionStatus.RUNNING
            self.sessions.save(session)
            self._run(session, notes=text)
        return session

    def approve(self, session_id: str) -> OrchestratorSession:
        """Approve a PROPOSE session's pending plan and run it (gap G3).

        A propose-mode session parks at ``await_approval`` with status RUNNING;
        without this it could never execute. Approving runs the loop to completion.
        """
        session = self.sessions.get(session_id)
        if session.autonomy is not Autonomy.PROPOSE:
            raise GadziriroError("approve is only valid for a propose-mode session")
        if session.status is not SessionStatus.RUNNING:
            raise GadziriroError("session is not awaiting approval")
        session.add_message("user", "approved")
        self.sessions.save(session)
        self._run(session)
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

    #: Stop after this many consecutive rounds that produce no scoreable
    #: candidate, so a plan of only non-producing steps can't burn the whole
    #: budget silently (gap G9).
    _NO_SCORE_LIMIT = 2

    def _run(self, session: OrchestratorSession, notes: str = "") -> None:
        no_score_streak = 0
        while True:
            ctx = self._context(session, notes=notes)
            plan = self.brain.propose_plan(session.goal, ctx)
            results = [self.executor.run(step) for step in plan.steps]
            candidate = self._candidate_ref(results)
            score = self._score(candidate, session.eval_prompts) if candidate else None

            action = self.brain.critique(session.goal, ctx, score)

            improved = score is not None and (
                session.best_score is None or score > session.best_score
            )
            if improved:
                session.best_score = score
                session.best_ref = candidate  # type: ignore[assignment]

            # G6: auto-rollback mode reverts on a regression, where full-auto
            # merely leaves the pin where it was. Nothing is mutated (the registry
            # is append-only, so the prior best is still intact) — the revert is
            # an explicit ROLLBACK verdict a client can read, and the run stops.
            # This is observable now that a destructive op can actually regress
            # (gap G7); under the monotonic fine-tune climb it never fires.
            if (
                session.autonomy is Autonomy.AUTO_ROLLBACK
                and score is not None
                and session.best_score is not None
                and score < session.best_score
            ):
                action = NextAction(
                    ActionKind.ROLLBACK,
                    reason=(
                        f"regression {score:.4f} < best {session.best_score:.4f}; "
                        f"rolled back to {session.best_ref}"
                    ),
                )

            # G9: no scoreable candidate this round -> count; stop the run if it
            # keeps happening instead of spinning to the budget doing nothing.
            if score is None:
                no_score_streak += 1
                if no_score_streak >= self._NO_SCORE_LIMIT and action.should_continue:
                    action = NextAction(
                        ActionKind.STOP_NO_IMPROVEMENT,
                        reason=(
                            f"no scoreable candidate for {no_score_streak} "
                            "consecutive rounds"
                        ),
                    )
            else:
                no_score_streak = 0

            # G10: emit STOP_BUDGET on the final allowed round instead of silently
            # falling out of the loop with no verdict clients can read.
            if action.should_continue and len(session.rounds) + 1 >= self.max_rounds:
                action = NextAction(
                    ActionKind.STOP_BUDGET,
                    reason=f"stopped at the {self.max_rounds}-round budget",
                )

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
                session.status = (
                    SessionStatus.COMPLETED
                    if action.kind is ActionKind.STOP_TARGET_HIT
                    else SessionStatus.STOPPED
                )
                self.sessions.save(session)
                return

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
            session_id=session.id,
        )

    @staticmethod
    def _candidate_ref(results: list[ToolResult]) -> Optional[str]:
        """The newest model a producing step registered this round, if any."""
        for res in reversed(results):
            if res.ok and res.model_ref and res.tool in {t.value for t in _PRODUCING}:
                return res.model_ref
        return None

    def _score(
        self, ref: str, eval_prompts: Optional[list[str]] = None
    ) -> Optional[float]:
        args: dict[str, object] = {"ref": ref}
        if eval_prompts:  # G2: score against the session's custom suite when set
            args["prompts"] = list(eval_prompts)
        res = self.executor.run(PlanStep(ToolName.EVALUATE, args))
        return res.score if res.ok else None
