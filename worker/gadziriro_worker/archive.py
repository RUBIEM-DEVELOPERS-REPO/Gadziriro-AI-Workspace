"""Pack/unpack a saved-model directory as a single artifact blob (no ML imports).

A saved model is a directory (safetensors + config + tokenizer). The control
plane stores one opaque blob per model version, so the worker tars the save
directory into ``artifact.bin`` and unpacks staged source blobs the same way.
Large merged models should instead be written to shared storage with a manifest
pointer (see worker/README.md); LoRA adapters are small enough to inline.
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path


def pack_dir(path: Path) -> bytes:
    """Return a gzipped tar of everything under ``path``."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(path, arcname=".")
    return buf.getvalue()


def unpack_to(data: bytes, dest: Path) -> Path:
    """Extract a gzipped tar blob into ``dest`` and return it."""
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        tar.extractall(dest)  # inputs are produced by this system, not untrusted
    return dest
