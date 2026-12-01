"""Train Studio routes (chat-driven weight-training orchestrator).

Open to ``DATA_SCIENTIST`` and ``ADMIN``. A session is started with a plain-
language goal; in full-auto mode the loop runs to completion before the response
returns (mock brain is fast). The chat UI polls ``GET /sessions/{id}`` for the
live transcript, rounds and current best model.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ...auth.base import Principal, Role
from ...orchestrator.session import Autonomy
from ..deps import get_orchestrator, require_any_role
from ..registry import register_router

router = APIRouter(tags=["orchestrator"])

_require = require_any_role(Role.DATA_SCIENTIST, Role.ADMIN)


class StartSessionIn(BaseModel):
    """Start a Train Studio session from a plain-language goal."""

    goal: str
    base_model: str
    target_metric: str = "eval_accuracy"
    target_value: float = 0.9
    autonomy: str = Autonomy.FULL_AUTO.value
    dataset_refs: list[str] = Field(default_factory=list)
    eval_prompts: list[str] = Field(default_factory=list)


class MessageIn(BaseModel):
    """A steering chat message for an in-flight session."""

    text: str


@router.post("/sessions")
def start_session(
    body: StartSessionIn,
    orch: Annotated[Any, Depends(get_orchestrator)],
    _: Annotated[Principal, Depends(_require)],
) -> dict[str, Any]:
    """Create a session; full-auto runs the loop before returning."""
    session = orch.start(
        goal=body.goal,
        base_model=body.base_model,
        target_metric=body.target_metric,
        target_value=body.target_value,
        autonomy=Autonomy(body.autonomy),
        dataset_refs=body.dataset_refs,
        eval_prompts=body.eval_prompts,
    )
    return session.as_dict()


@router.post("/sessions/{session_id}/message")
def send_message(
    session_id: str,
    body: MessageIn,
    orch: Annotated[Any, Depends(get_orchestrator)],
    _: Annotated[Principal, Depends(_require)],
) -> dict[str, Any]:
    """Add a steering message and continue the loop if still running."""
    return orch.message(session_id, body.text).as_dict()


@router.post("/sessions/{session_id}/approve")
def approve_session(
    session_id: str,
    orch: Annotated[Any, Depends(get_orchestrator)],
    _: Annotated[Principal, Depends(_require)],
) -> dict[str, Any]:
    """Approve a propose-mode session's pending plan and run it (gap G3)."""
    return orch.approve(session_id).as_dict()


@router.get("/sessions/{session_id}")
def get_session(
    session_id: str,
    orch: Annotated[Any, Depends(get_orchestrator)],
    _: Annotated[Principal, Depends(_require)],
) -> dict[str, Any]:
    """Return one session's full transcript (for the chat UI to poll)."""
    return orch.sessions.get(session_id).as_dict()


@router.get("/sessions")
def list_sessions(
    orch: Annotated[Any, Depends(get_orchestrator)],
    _: Annotated[Principal, Depends(_require)],
) -> list[dict[str, Any]]:
    """List sessions, newest first."""
    return [s.as_dict() for s in orch.sessions.list()]


register_router("/api/orchestrator", router)
