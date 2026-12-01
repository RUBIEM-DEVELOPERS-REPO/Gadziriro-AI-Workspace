"""Integration tests for the Train Studio gateway wiring (mock brain, full-auto)."""

from __future__ import annotations

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from gadziriro.audit.log import AuditLog
from gadziriro.auth.base import Role
from gadziriro.auth.store import SqlUserStore
from gadziriro.core.config import Settings
from gadziriro.core.objectstore import LocalObjectStore
from gadziriro.gateway.app import create_app
from gadziriro.registry.base import LineageRecord
from gadziriro.registry.store import ObjectStoreRegistry
from gadziriro.runtime.mock import MockRuntimeAdapter
from gadziriro.sessions.manager import SessionManager
from gadziriro.tracking.store import ObjectStoreTracker


@pytest.fixture()
def client(tmp_path) -> TestClient:
    cheap = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    store = SqlUserStore(f"sqlite:///{tmp_path / 'auth.db'}", hasher=cheap)
    store.create_user("sci", "sci-pw", {Role.DATA_SCIENTIST})
    store.create_user("ana", "ana-pw", {Role.ANALYST})

    audit = AuditLog(path=tmp_path / "audit.jsonl")
    manager = SessionManager(MockRuntimeAdapter(gpu_count=1), audit=audit)

    object_store = LocalObjectStore(tmp_path / "objectstore")
    registry = ObjectStoreRegistry(object_store)
    tracker = ObjectStoreTracker(object_store)
    # Base model the orchestrator will train from.
    registry.add_model("llama", b"W" * 4000, lineage=LineageRecord(dataset_refs=()))

    settings = Settings(data_dir=tmp_path / "data")  # brain_kind defaults to "mock"
    settings.ensure_dirs()
    app = create_app(
        settings,
        user_store=store,
        session_manager=manager,
        audit=audit,
        object_store=object_store,
        registry=registry,
        tracker=tracker,
    )
    return TestClient(app)


def _login(client: TestClient, username: str, password: str) -> None:
    resp = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200


def test_full_auto_session_runs_and_persists(client: TestClient) -> None:
    _login(client, "sci", "sci-pw")
    r = client.post(
        "/api/orchestrator/sessions",
        json={"goal": "raise accuracy", "base_model": "llama@1", "target_value": 1.0},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] in {"completed", "stopped"}
    sid = body["id"]
    # G5: candidate is scoped to the session; G1: the score climbs over rounds.
    assert body["best_ref"] == f"llama-{sid}-trained@4"
    assert len(body["rounds"]) >= 4

    got = client.get(f"/api/orchestrator/sessions/{sid}")
    assert got.status_code == 200
    assert got.json()["id"] == sid

    listed = client.get("/api/orchestrator/sessions")
    assert listed.status_code == 200
    assert any(s["id"] == sid for s in listed.json())


def test_steering_message_accepted(client: TestClient) -> None:
    _login(client, "sci", "sci-pw")
    sid = client.post(
        "/api/orchestrator/sessions",
        json={"goal": "g", "base_model": "llama@1", "target_value": 0.0},
    ).json()["id"]
    r = client.post(
        f"/api/orchestrator/sessions/{sid}/message", json={"text": "focus on recall"}
    )
    assert r.status_code == 200
    assert any(m["text"] == "focus on recall" for m in r.json()["messages"])


def test_analyst_forbidden(client: TestClient) -> None:
    _login(client, "ana", "ana-pw")
    assert (
        client.post(
            "/api/orchestrator/sessions",
            json={"goal": "g", "base_model": "llama@1"},
        ).status_code
        == 403
    )
    assert client.get("/api/orchestrator/sessions").status_code == 403
