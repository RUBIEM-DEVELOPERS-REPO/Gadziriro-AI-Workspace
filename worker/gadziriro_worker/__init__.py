"""Gadziriro GPU worker — real weight ops via unsloth.

This package runs **only** on a GPU node, in its own environment (see
``worker/requirements.txt``). It is deliberately **not** importable by, or a
dependency of, the sealed control plane (`backend/gadziriro`). All heavy ML
imports (unsloth, torch, trl, transformers) are done lazily inside the op
functions, so this module imports cleanly for unit-testing the plumbing without a
GPU.

Protocol with the control plane (``UnslothWeightBackend``): the control plane
stages a job directory with ``in/spec.json`` (+ ``in/*.bin`` inputs) and expects
``out/artifact.bin`` (+ ``out/metrics.json`` for fine-tune). The job directory is
passed via ``GADZ_JOB_DIR`` (preferred) or ``--job-dir``. Base models and datasets
are loaded from the air-gapped local cache (``GADZ_MODEL_CACHE``); the worker never
reaches the network (``HF_HUB_OFFLINE``/``TRANSFORMERS_OFFLINE`` are set by the
dispatcher).
"""

from __future__ import annotations

__all__ = ["main"]


def main() -> int:
    from .cli import main as _main

    return _main()
