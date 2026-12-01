"""The brain's action space — typed wrappers over the existing model-ops.

Each tool is a thin, audited adapter that calls a Phase-1/2 op
(:mod:`gadziriro.modelstudio`, :mod:`gadziriro.weighttools`,
:mod:`gadziriro.evaluation`) and returns a JSON-able :class:`ToolResult` the loop,
the transcript and the chat UI all consume. No tool invents behavior; they only
compose what the registry/tracker already provide, and every invocation emits an
:class:`~gadziriro.audit.base.AuditEvent` (``action="orchestrator.<tool>"``) with
metadata only — never dataset bytes or model payloads.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from ..audit.base import AuditEvent, AuditSink
from ..core.errors import GadziriroError
from ..core.objectstore import ObjectStore
from ..evaluation.base import EvalItem
from ..evaluation.diff import model_diff
from ..evaluation.harness import compare, evaluate, reference_answer
from ..modelstudio.base import ExportFormat
from ..modelstudio.export import export_model
from ..modelstudio.finetune import run_finetune, spec_from_form
from ..registry.store import ObjectStoreRegistry
from ..tracking.store import ObjectStoreTracker
from ..weighttools.edit import FactEdit, apply_edits
from ..weighttools.ops import QuantMethod, inspect, merge, prune, quantize
from .brain.base import PlanStep, ToolName

# A deterministic default eval suite deliberately spread across difficulty bands
# so a freshly trained (higher-version) model answers strictly more of it —
# making the full-auto score CLIMB round over round (v1 0.40 -> v2 0.60 ->
# v3 0.80 -> v4 1.00 under the mock harness), instead of saturating at 1.0 from
# version 1. This is what makes multi-round convergence observable (gap G1).
# Difficulties (harness `_difficulty`) vs the per-version mistake-rate thresholds
# (v1=35, v2=25, v3=15, v4+=5) are noted per prompt; keep the spread if editing.
DEFAULT_PROMPTS: tuple[str, ...] = (
    # always correct (difficulty >= 35)
    "capital of France",  # 74
    "2 + 2",  # 98
    "color of grass",  # 45
    "capital of Japan",  # 38
    # correct from v2 (25 <= difficulty < 35)
    "author of Hamlet",  # 33
    "closest planet to the sun",  # 25
    # correct from v3 (15 <= difficulty < 25)
    "opposite of up",  # 20
    "sum of angles in a triangle",  # 15
    # correct from v4 (5 <= difficulty < 15)
    "half of 50",  # 10
    "chemical symbol for oxygen",  # 7
)


def default_suite(prompts: Optional[list[str]] = None) -> list[EvalItem]:
    """Build an eval suite whose expected answers are the harness ground truth."""
    chosen = tuple(prompts) if prompts else DEFAULT_PROMPTS
    return [EvalItem(prompt=p, expected=reference_answer(p)) for p in chosen]


@dataclass(frozen=True)
class ToolResult:
    """Structured outcome of one tool call."""

    tool: str
    ok: bool
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    model_ref: str = ""
    score: Optional[float] = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "ok": self.ok,
            "summary": self.summary,
            "data": dict(self.data),
            "model_ref": self.model_ref,
            "score": self.score,
        }


class ToolExecutor:
    """Runs a :class:`PlanStep` against the injected stores and audits it.

    ``object_store`` is required only by the ``export`` tool; omit it and an
    export step fails cleanly with a :class:`ToolResult` ``ok=False``.
    """

    def __init__(
        self,
        registry: ObjectStoreRegistry,
        tracker: ObjectStoreTracker,
        audit: AuditSink,
        *,
        actor: str = "orchestrator",
        object_store: Optional[ObjectStore] = None,
    ) -> None:
        self.registry = registry
        self.tracker = tracker
        self.audit = audit
        self.actor = actor
        self.object_store = object_store

    # -- public -----------------------------------------------------------
    def run(self, step: PlanStep) -> ToolResult:
        """Dispatch one plan step; never raises — failures come back as results."""
        handler = self._HANDLERS.get(step.tool)
        if handler is None:  # pragma: no cover - guarded by the enum
            return ToolResult(step.tool.value, False, f"unknown tool {step.tool}")
        try:
            result = handler(self, dict(step.args))
        except (GadziriroError, KeyError, ValueError, TypeError) as exc:
            result = ToolResult(step.tool.value, False, f"{type(exc).__name__}: {exc}")
        self._audit(step.tool, result)
        return result

    # -- per-tool handlers ------------------------------------------------
    def _finetune(self, args: dict[str, Any]) -> ToolResult:
        spec = spec_from_form(args)
        res = run_finetune(self.registry, self.tracker, spec)
        # G8: report ONE authoritative score — the harness eval of the produced
        # model, the same metric the loop scores and adopts on. The training-side
        # estimate (metrics.eval_accuracy) stays in `data` for context, but is no
        # longer surfaced as a second, unrelated `score`.
        harness = evaluate(self.registry, res.model_ref, default_suite())
        return ToolResult(
            "finetune",
            True,
            f"trained {res.model_ref} via {res.method.value}",
            data={
                "metrics": dict(res.metrics),
                "run_id": res.run_id,
                "eval_score": harness.score,
            },
            model_ref=res.model_ref,
            score=harness.score,
        )

    def _merge(self, args: dict[str, Any]) -> ToolResult:
        mv = merge(
            self.registry,
            list(args["refs"]),
            args["out_name"],
            weights=args.get("weights"),
        )
        return ToolResult(
            "merge", True, f"merged -> {mv.ref}", data=dict(mv.meta), model_ref=mv.ref
        )

    def _quantize(self, args: dict[str, Any]) -> ToolResult:
        mv = quantize(
            self.registry, args["ref"], QuantMethod(args["method"]), args["out_name"]
        )
        return ToolResult(
            "quantize",
            True,
            f"quantized -> {mv.ref}",
            data=dict(mv.meta),
            model_ref=mv.ref,
        )

    def _prune(self, args: dict[str, Any]) -> ToolResult:
        mv = prune(
            self.registry, args["ref"], float(args["sparsity"]), args["out_name"]
        )
        return ToolResult(
            "prune", True, f"pruned -> {mv.ref}", data=dict(mv.meta), model_ref=mv.ref
        )

    def _edit(self, args: dict[str, Any]) -> ToolResult:
        edits = [FactEdit(**e) for e in args["edits"]]
        mv = apply_edits(self.registry, args["ref"], edits, args["out_name"])
        return ToolResult(
            "edit",
            True,
            f"edited {len(edits)} fact(s) -> {mv.ref}",
            data=dict(mv.meta),
            model_ref=mv.ref,
        )

    def _evaluate(self, args: dict[str, Any]) -> ToolResult:
        suite = default_suite(args.get("prompts"))
        res = evaluate(
            self.registry,
            args["ref"],
            suite,
            suite_name=args.get("suite_name", "default"),
        )
        return ToolResult(
            "evaluate",
            True,
            f"{args['ref']} scored {res.score:.4f} on {res.suite}",
            data={"suite": res.suite, "per_item": list(res.per_item)},
            model_ref=args["ref"],
            score=res.score,
        )

    def _compare(self, args: dict[str, Any]) -> ToolResult:
        suite = default_suite(args.get("prompts"))
        res = compare(self.registry, args["a_ref"], args["b_ref"], suite)
        return ToolResult(
            "compare",
            True,
            f"{args['a_ref']} vs {args['b_ref']}: delta {res.score_delta:+.4f}",
            data={
                "score_a": res.score_a,
                "score_b": res.score_b,
                "score_delta": res.score_delta,
            },
        )

    def _diff(self, args: dict[str, Any]) -> ToolResult:
        suite = default_suite(args["prompts"]) if args.get("prompts") else None
        res = model_diff(self.registry, args["a_ref"], args["b_ref"], suite)
        return ToolResult(
            "diff",
            True,
            f"diff {args['a_ref']} vs {args['b_ref']}",
            data={
                "score_delta": res.score_delta,
                "weight_summary": dict(res.weight_summary),
            },
        )

    def _export(self, args: dict[str, Any]) -> ToolResult:
        if self.object_store is None:
            return ToolResult("export", False, "no object store configured for export")
        artifact = export_model(
            self.registry,
            args["model_ref"],
            ExportFormat(args.get("fmt", "safetensors")),
            self.object_store,
        )
        return ToolResult(
            "export",
            True,
            f"exported {artifact.model_ref} as {artifact.fmt.value}",
            data={"path_or_key": artifact.path_or_key, "fmt": artifact.fmt.value},
            model_ref=artifact.model_ref,
        )

    def _inspect(self, args: dict[str, Any]) -> ToolResult:
        info = inspect(self.registry, args["ref"])
        return ToolResult(
            "inspect",
            True,
            f"{info['ref']}: {info['param_count']} params, {info['num_layers']} layers",
            data=info,
            model_ref=info["ref"],
        )

    # -- audit ------------------------------------------------------------
    def _audit(self, tool: ToolName, result: ToolResult) -> None:
        self.audit.append(
            AuditEvent(
                actor=self.actor,
                action=f"orchestrator.{tool.value}",
                target=result.model_ref,
                reason=result.summary,
                level="info" if result.ok else "warn",
                meta={"ok": result.ok, "score": result.score},
            )
        )

    _HANDLERS = {
        ToolName.FINETUNE: _finetune,
        ToolName.MERGE: _merge,
        ToolName.QUANTIZE: _quantize,
        ToolName.PRUNE: _prune,
        ToolName.EDIT: _edit,
        ToolName.EVALUATE: _evaluate,
        ToolName.COMPARE: _compare,
        ToolName.DIFF: _diff,
        ToolName.EXPORT: _export,
        ToolName.INSPECT: _inspect,
    }
