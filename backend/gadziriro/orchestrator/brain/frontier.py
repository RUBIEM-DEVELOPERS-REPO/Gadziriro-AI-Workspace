"""FrontierBrain — a cloud LLM brain, gated by the egress policy.

This is the product's first and only legitimate outbound caller. Every completion
is gated through :class:`~gadziriro.policy.egress.EgressPolicy` BEFORE any socket
is opened: when egress is disabled (the default) or the host is out of scope, the
call raises :class:`PolicyDenied` and an ``egress.deny`` audit row is written; when
allowed, an ``egress.allow`` row is written and the request proceeds. Audit meta
records only the service name — never the prompt or any dataset/model payload.

The API key is read from the environment at call time (never stored in Settings).
A ``completer`` may be injected for tests so the gate is exercised without network.
"""

from __future__ import annotations

import os
from typing import Any, Callable, Optional

from ...audit.base import AuditEvent, AuditSink
from ...core.errors import GadziriroError
from ...policy.egress import EgressPolicy
from .base import BrainKind
from .llm import LLMBrain

_ANTHROPIC_VERSION = "2023-06-01"


class FrontierBrain(LLMBrain):
    """Drives the loop with a cloud LLM (default: Anthropic Claude)."""

    kind = BrainKind.FRONTIER

    def __init__(
        self,
        model: str,
        egress: EgressPolicy,
        audit: AuditSink,
        *,
        host: str = "api.anthropic.com",
        actor: str = "orchestrator",
        max_tokens: int = 1024,
        completer: Optional[Callable[[str], str]] = None,
    ) -> None:
        self.model = model
        self.egress = egress
        self.audit = audit
        self.host = host
        self.actor = actor
        self.max_tokens = max_tokens
        self._completer = completer

    def _complete(self, prompt: str) -> str:
        self._gate()  # raises PolicyDenied (+ audits) before any outbound attempt
        if self._completer is not None:
            return self._completer(prompt)
        return self._call_anthropic(prompt)

    # -- egress gate ------------------------------------------------------
    def _gate(self) -> None:
        try:
            self.egress.check(self.host, actor=self.actor)
        except Exception:
            self.audit.append(
                AuditEvent(
                    actor=self.actor,
                    action="egress.deny",
                    target=self.host,
                    level="security",
                    meta={"service": "anthropic"},
                )
            )
            raise
        self.audit.append(
            AuditEvent(
                actor=self.actor,
                action="egress.allow",
                target=self.host,
                level="info",
                meta={"service": "anthropic"},
            )
        )

    # -- transport --------------------------------------------------------
    def _call_anthropic(self, prompt: str) -> str:
        key = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get(
            "GADZIRIRO_ANTHROPIC_API_KEY"
        )
        if not key:
            raise GadziriroError("ANTHROPIC_API_KEY not set for the frontier brain")
        import httpx  # lazy, mirrors auth/sso.py

        resp = httpx.post(
            f"https://{self.host}/v1/messages",
            headers={
                "x-api-key": key,
                "anthropic-version": _ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            json={
                "model": self.model,
                "max_tokens": self.max_tokens,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=120.0,
        )
        resp.raise_for_status()
        return self._text_from(resp.json())

    @staticmethod
    def _text_from(data: dict[str, Any]) -> str:
        blocks = data.get("content", [])
        return "".join(
            b.get("text", "")
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text"
        )
