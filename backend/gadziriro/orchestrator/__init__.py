"""Chat-driven weight-training orchestrator (Train Studio).

A pluggable "brain" (mock / local / egress-gated frontier LLM) turns a plain-
language goal into a plan over the existing model-ops (finetune, merge, quantize,
prune, direct edit, evaluate, export) and runs it as a full-auto loop until a
target metric is hit or a guardrail stops it. Every weight change registers a new
lineage-linked model version (append-only; rollback = pin the prior ref) and is
audited.
"""
