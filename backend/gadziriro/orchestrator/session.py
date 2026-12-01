"""Orchestrator sessions — the persisted chat + run transcript.

A session is one Train-Studio conversation: the goal, the target metric, the
rounds the loop ran (each with its plan, tool results and score), the running
chat messages, and the current best model ref. It is stored as a single JSON
document under ``orchestrator/<id>.json`` (same read-modify-write pattern as
:class:`~gadziriro.tracking.store.ObjectStoreTracker`), so the chat UI can poll
:meth:`ObjectStoreSessionStore.get` and render live progress.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from ..core.errors import NotFound
from ..core.objectstore import ObjectStore

_SESSIONS = "orchestrator"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _key(session_id: str) -> str:
    return f"{_SESSIONS}/{session_id}.json"


class Autonomy(str, Enum):
    """How much the agent may do on its own."""

    FULL_AUTO = "full_auto"  # plan -> act -> eval -> critique -> repeat
    AUTO_ROLLBACK = "auto_rollback"  # act, but roll back on regression
    PROPOSE = "propose"  # plan only; wait for approval to act


class SessionStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass
class ChatMessage:
    role: str  # "user" | "agent" | "system"
    text: str
    ts: str = field(default_factory=_now_iso)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RoundRecord:
    """One loop round: the plan, every tool result, the resulting score."""

    index: int
    plan: dict[str, Any]
    results: list[dict[str, Any]]
    score: Optional[float]
    best_ref: str
    action: dict[str, Any]
    ts: str = field(default_factory=_now_iso)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class OrchestratorSession:
    """A full Train-Studio session document."""

    id: str
    goal: str
    base_model: str
    target_metric: str
    target_value: float
    autonomy: Autonomy
    brain_kind: str
    status: SessionStatus = SessionStatus.PENDING
    dataset_refs: list[str] = field(default_factory=list)
    # Optional custom scoring suite for the loop (gap G2): when set, the loop
    # scores candidates against these prompts instead of the built-in suite, so a
    # brain/operator can define what "better" means for this run.
    eval_prompts: list[str] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    rounds: list[dict[str, Any]] = field(default_factory=list)
    best_ref: str = ""
    best_score: Optional[float] = None
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def add_message(self, role: str, text: str) -> None:
        self.messages.append(ChatMessage(role=role, text=text).as_dict())
        self.updated_at = _now_iso()

    def add_round(self, record: RoundRecord) -> None:
        self.rounds.append(record.as_dict())
        self.updated_at = _now_iso()

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["autonomy"] = self.autonomy.value
        data["status"] = self.status.value
        return data

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "OrchestratorSession":
        return OrchestratorSession(
            id=data["id"],
            goal=data["goal"],
            base_model=data["base_model"],
            target_metric=data["target_metric"],
            target_value=float(data["target_value"]),
            autonomy=Autonomy(data["autonomy"]),
            brain_kind=data["brain_kind"],
            status=SessionStatus(data.get("status", "pending")),
            dataset_refs=list(data.get("dataset_refs", [])),
            eval_prompts=list(data.get("eval_prompts", [])),
            messages=list(data.get("messages", [])),
            rounds=list(data.get("rounds", [])),
            best_ref=data.get("best_ref", ""),
            best_score=data.get("best_score"),
            created_at=data.get("created_at", _now_iso()),
            updated_at=data.get("updated_at", _now_iso()),
        )


class ObjectStoreSessionStore:
    """Persist :class:`OrchestratorSession` documents in an object store."""

    def __init__(self, store: ObjectStore) -> None:
        self._store = store

    def create(
        self,
        *,
        goal: str,
        base_model: str,
        target_metric: str,
        target_value: float,
        autonomy: Autonomy,
        brain_kind: str,
        dataset_refs: Optional[list[str]] = None,
        eval_prompts: Optional[list[str]] = None,
    ) -> OrchestratorSession:
        session = OrchestratorSession(
            id=f"os-{uuid.uuid4().hex[:12]}",
            goal=goal,
            base_model=base_model,
            target_metric=target_metric,
            target_value=target_value,
            autonomy=autonomy,
            brain_kind=brain_kind,
            dataset_refs=list(dataset_refs or []),
            eval_prompts=list(eval_prompts or []),
        )
        self.save(session)
        return session

    def save(self, session: OrchestratorSession) -> None:
        session.updated_at = _now_iso()
        self._store.put(
            _key(session.id),
            json.dumps(session.as_dict(), sort_keys=True).encode("utf-8"),
        )

    def get(self, session_id: str) -> OrchestratorSession:
        key = _key(session_id)
        if not self._store.exists(key):
            raise NotFound(f"orchestrator session not found: {session_id}")
        return OrchestratorSession.from_dict(
            json.loads(self._store.get(key).decode("utf-8"))
        )

    def list(self) -> list[OrchestratorSession]:
        out: list[OrchestratorSession] = []
        for key in self._store.list(f"{_SESSIONS}/"):
            if not key.endswith(".json"):
                continue
            out.append(
                OrchestratorSession.from_dict(
                    json.loads(self._store.get(key).decode("utf-8"))
                )
            )
        out.sort(key=lambda s: s.created_at, reverse=True)
        return out
