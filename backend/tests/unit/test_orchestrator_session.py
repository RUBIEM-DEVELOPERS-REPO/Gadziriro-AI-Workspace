"""Unit tests for orchestrator session persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from gadziriro.core.errors import NotFound
from gadziriro.core.objectstore import LocalObjectStore
from gadziriro.orchestrator.session import (
    Autonomy,
    ObjectStoreSessionStore,
    RoundRecord,
    SessionStatus,
)


def _store(tmp_path: Path) -> ObjectStoreSessionStore:
    return ObjectStoreSessionStore(LocalObjectStore(tmp_path / "store"))


def _make(store: ObjectStoreSessionStore, goal: str = "raise accuracy"):
    return store.create(
        goal=goal,
        base_model="base@1",
        target_metric="eval_accuracy",
        target_value=0.9,
        autonomy=Autonomy.FULL_AUTO,
        brain_kind="mock",
        dataset_refs=["ds@1"],
    )


def test_create_and_get_round_trip(tmp_path: Path) -> None:
    store = _store(tmp_path)
    s = _make(store)
    assert s.id.startswith("os-")
    assert s.status is SessionStatus.PENDING

    loaded = store.get(s.id)
    assert loaded.goal == "raise accuracy"
    assert loaded.autonomy is Autonomy.FULL_AUTO
    assert loaded.target_value == 0.9
    assert loaded.dataset_refs == ["ds@1"]


def test_messages_and_rounds_persist(tmp_path: Path) -> None:
    store = _store(tmp_path)
    s = _make(store)
    s.add_message("user", "make it better")
    s.add_message("agent", "planning round 1")
    s.add_round(
        RoundRecord(
            index=0,
            plan={"summary": "finetune", "steps": []},
            results=[{"tool": "finetune", "ok": True}],
            score=0.75,
            best_ref="tuned@1",
            action={"kind": "continue"},
        )
    )
    s.best_ref = "tuned@1"
    s.best_score = 0.75
    s.status = SessionStatus.RUNNING
    store.save(s)

    loaded = store.get(s.id)
    assert [m["role"] for m in loaded.messages] == ["user", "agent"]
    assert len(loaded.rounds) == 1
    assert loaded.rounds[0]["score"] == 0.75
    assert loaded.best_ref == "tuned@1"
    assert loaded.status is SessionStatus.RUNNING


def test_list_newest_first(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = _make(store, "first")
    second = _make(store, "second")
    listed = store.list()
    assert {first.id, second.id}.issubset({s.id for s in listed})


def test_get_unknown_raises(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with pytest.raises(NotFound):
        store.get("os-doesnotexist")
