"""Air-gapped base-model resolution + quant-method mapping (no ML imports).

Base models are pre-staged by an admin under ``GADZ_MODEL_CACHE``; the worker
loads them from a local path and never downloads. A missing model is a hard
error, never a network fetch — that is what keeps the seal intact.
"""

from __future__ import annotations

from pathlib import Path

#: Gadziriro QuantMethod value -> unsloth GGUF quantization_method.
#: GPTQ/AWQ are not GGUF schemes; map them to the nearest supported GGUF preset
#: for the mock-compatible surface (a real deployment can widen this).
QUANT_MAP: dict[str, str] = {
    "gguf": "q4_k_m",
    "gptq": "q4_k_m",
    "awq": "q5_k_m",
}


def resolve_base_model(cache: Path, ref: str) -> Path:
    """Return the local path for ``ref`` under ``cache`` or raise.

    Accepts ``"name"`` or ``"name@version"``; tries ``<cache>/<name>@<version>``
    then ``<cache>/<name>``. Never reaches the network.
    """
    name, _, version = ref.partition("@")
    candidates = []
    if version:
        candidates.append(cache / f"{name}@{version}")
    candidates.append(cache / name)
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError(
        f"base model not staged in local cache: {ref} "
        f"(looked under {cache}); stage it out-of-band — the worker never downloads"
    )


def quant_method(method: str) -> str:
    """Map a Gadziriro quant method to an unsloth GGUF quantization method."""
    try:
        return QUANT_MAP[method.lower()]
    except KeyError as exc:
        raise ValueError(f"unsupported quant method: {method!r}") from exc
