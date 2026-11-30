"""LocalBrain — an air-gapped brain backed by a localhost model (e.g. Ollama).

``127.0.0.1`` is not egress, so this brain preserves the zero-egress promise: it
never goes through the egress policy. A ``completer`` can be injected for tests so
no real HTTP happens.
"""

from __future__ import annotations

from typing import Callable, Optional

from .base import BrainKind
from .llm import LLMBrain


class LocalBrain(LLMBrain):
    """Drives the loop with a model served locally over HTTP (Ollama-style)."""

    kind = BrainKind.LOCAL

    def __init__(
        self,
        model: str,
        base_url: str = "http://127.0.0.1:11434",
        *,
        completer: Optional[Callable[[str], str]] = None,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self._completer = completer

    def _complete(self, prompt: str) -> str:
        if self._completer is not None:
            return self._completer(prompt)
        import httpx  # lazy, mirrors auth/sso.py

        resp = httpx.post(
            f"{self.base_url}/api/generate",
            json={"model": self.model, "prompt": prompt, "stream": False},
            timeout=60.0,
        )
        resp.raise_for_status()
        return resp.json().get("response", "")
