"""Job-directory I/O shared by every worker op (no ML imports)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def job_dir(cli_arg: str | None = None) -> Path:
    """Resolve the shared job directory (``GADZ_JOB_DIR`` wins over ``--job-dir``)."""
    path = os.environ.get("GADZ_JOB_DIR") or cli_arg
    if not path:
        raise SystemExit("job directory not set (GADZ_JOB_DIR or --job-dir)")
    return Path(path)


def read_spec(root: Path) -> dict[str, Any]:
    """Load ``in/spec.json``."""
    return json.loads((root / "in" / "spec.json").read_text())


def read_input(root: Path, name: str) -> bytes:
    """Read a staged input blob from ``in/``."""
    return (root / "in" / name).read_bytes()


def model_cache() -> Path:
    """The air-gapped local model/dataset cache (``GADZ_MODEL_CACHE``)."""
    return Path(os.environ.get("GADZ_MODEL_CACHE", "/models"))


def write_artifact(
    root: Path, data: bytes, metrics: dict[str, Any] | None = None
) -> None:
    """Write ``out/artifact.bin`` (+ ``out/metrics.json`` when given)."""
    out = root / "out"
    out.mkdir(parents=True, exist_ok=True)
    (out / "artifact.bin").write_bytes(data)
    if metrics is not None:
        (out / "metrics.json").write_text(json.dumps(metrics, sort_keys=True))
