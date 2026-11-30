"""Unit tests for the brain adapters (mock, local, frontier) + factory + egress."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gadziriro.audit.log import AuditLog
from gadziriro.core.config import Settings
from gadziriro.core.errors import GadziriroError, PolicyDenied
from gadziriro.orchestrator.brain.base import ActionKind, BrainContext, ToolName
from gadziriro.orchestrator.brain.factory import get_brain
from gadziriro.orchestrator.brain.frontier import FrontierBrain
from gadziriro.orchestrator.brain.local import LocalBrain
from gadziriro.orchestrator.brain.mock import MockBrain
from gadziriro.policy.egress import EgressPolicy


def _ctx(**kw) -> BrainContext:
    base = dict(
        base_model="llama@1",
        target_metric="eval_accuracy",
        target_value=0.9,
        dataset_refs=("ds@1",),
    )
    base.update(kw)
    return BrainContext(**base)


def _records(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


# -- MockBrain ------------------------------------------------------------
def test_mock_plan_is_a_finetune_step() -> None:
    plan = MockBrain().propose_plan("make it smart", _ctx())
    assert len(plan.steps) == 1
    assert plan.steps[0].tool is ToolName.FINETUNE
    assert plan.steps[0].args["output_name"] == "llama-trained"


def test_mock_critique_target_hit() -> None:
    action = MockBrain().critique("g", _ctx(), last_score=0.95)
    assert action.kind is ActionKind.STOP_TARGET_HIT


def test_mock_critique_no_improvement() -> None:
    action = MockBrain().critique(
        "g", _ctx(round_index=2, current_score=0.8), last_score=0.8
    )
    assert action.kind is ActionKind.STOP_NO_IMPROVEMENT


def test_mock_critique_continue() -> None:
    action = MockBrain().critique(
        "g", _ctx(round_index=1, current_score=0.5), last_score=0.7
    )
    assert action.kind is ActionKind.CONTINUE


# -- LLMBrain parsing (via LocalBrain + injected completer) ----------------
def test_llm_parses_valid_json_plan() -> None:
    payload = json.dumps(
        {
            "summary": "edit then eval",
            "steps": [
                {"tool": "edit", "args": {"ref": "llama@1"}, "rationale": "fix fact"}
            ],
        }
    )
    brain = LocalBrain("qwen3", completer=lambda _p: f"sure: {payload}")
    plan = brain.propose_plan("g", _ctx())
    assert [s.tool for s in plan.steps] == [ToolName.EDIT]


def test_llm_falls_back_on_garbage() -> None:
    brain = LocalBrain("qwen3", completer=lambda _p: "not json at all")
    plan = brain.propose_plan("g", _ctx())
    # Falls back to the deterministic heuristic (a finetune step).
    assert plan.steps[0].tool is ToolName.FINETUNE


def test_llm_falls_back_when_model_unreachable() -> None:
    def boom(_p: str) -> str:
        raise RuntimeError("connection refused")

    brain = LocalBrain("qwen3", completer=boom)
    plan = brain.propose_plan("g", _ctx())
    assert plan.steps[0].tool is ToolName.FINETUNE


# -- FrontierBrain egress gate --------------------------------------------
def test_frontier_denied_by_default(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    audit = AuditLog(path=audit_path)
    egress = EgressPolicy(enabled_egress=False)  # zero-egress default
    brain = FrontierBrain("claude-opus-5-5", egress, audit, completer=lambda _p: "{}")

    with pytest.raises(PolicyDenied):
        brain.propose_plan("g", _ctx())
    recs = _records(audit_path)
    assert any(r["action"] == "egress.deny" for r in recs)
    assert all(r["action"] != "egress.allow" for r in recs)


def test_frontier_allowed_with_scope_and_no_payload_leak(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    audit = AuditLog(path=audit_path)
    egress = EgressPolicy(allow_rules=["api.anthropic.com"], enabled_egress=True)
    secret_goal = "ZZTOPSECRETGOAL"
    payload = json.dumps({"summary": "s", "steps": [{"tool": "finetune", "args": {}}]})
    brain = FrontierBrain(
        "claude-opus-5-5", egress, audit, completer=lambda _p: payload
    )

    plan = brain.propose_plan(secret_goal, _ctx())
    assert plan.steps[0].tool is ToolName.FINETUNE
    recs = _records(audit_path)
    assert any(r["action"] == "egress.allow" for r in recs)
    # The prompt/goal must never land in the audit log.
    assert secret_goal not in audit_path.read_text()


# -- factory --------------------------------------------------------------
def test_factory_selects_by_settings(tmp_path: Path) -> None:
    audit = AuditLog(path=tmp_path / "a.jsonl")
    egress = EgressPolicy(enabled_egress=False)
    assert isinstance(get_brain(Settings(brain_kind="mock"), egress, audit), MockBrain)
    assert isinstance(
        get_brain(Settings(brain_kind="local"), egress, audit), LocalBrain
    )
    assert isinstance(
        get_brain(Settings(brain_kind="frontier"), egress, audit), FrontierBrain
    )


def test_factory_unknown_raises(tmp_path: Path) -> None:
    audit = AuditLog(path=tmp_path / "a.jsonl")
    egress = EgressPolicy(enabled_egress=False)
    with pytest.raises(GadziriroError):
        get_brain(Settings(brain_kind="bogus"), egress, audit)
