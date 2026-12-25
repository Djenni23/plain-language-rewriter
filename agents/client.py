"""Claude API access for the two subagents, with caching and cost accounting.

Three concerns are separated here so each can be tested on its own:

``LLMClient``
    The interface the subagents depend on. They never import the Anthropic SDK
    directly, so the whole pipeline can be exercised offline.

``AnthropicClient``
    The real implementation (R1). It calls the Claude API from this project's
    own code.

``CachingClient``
    A wrapper that stores every response on disk, keyed by the exact request.
    The directives require developing with the smallest suitable model and
    caching results during testing, so that the whole project stays under the
    US$10 budget. Re-running the evaluation after a change to the report costs
    nothing when the prompts have not changed.

``UsageTracker`` records tokens so the report can state real numbers.

Cost note: prices are read from ``agents/pricing.json`` and are **not**
hard-coded in this file. A price copied from memory into source code goes
stale silently and would put an unverifiable figure in the report. If the file
is missing, token counts are still reported and the cost is reported as
unknown, which is honest; it is never guessed.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

__all__ = [
    "Completion",
    "LLMClient",
    "AnthropicClient",
    "CachingClient",
    "ScriptedClient",
    "UsageTracker",
    "load_pricing",
]

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE = PROJECT_ROOT / ".cache"
PRICING_FILE = Path(__file__).parent / "pricing.json"


@dataclass(frozen=True)
class Completion:
    """One model response, with the tokens it cost."""

    text: str
    model: str
    input_tokens: int
    output_tokens: int
    from_cache: bool = False


class LLMClient(Protocol):
    """What the subagents need from a model. Nothing more."""

    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> Completion:
        ...


# --------------------------------------------------------------------------
# Usage and cost
# --------------------------------------------------------------------------

def load_pricing(path: Path = PRICING_FILE) -> dict[str, dict[str, float]]:
    """Load per-million-token prices, or return an empty mapping.

    The file is written by hand from the official pricing page and carries the
    date it was checked. It is not generated and not guessed.
    """
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("models", {})


@dataclass
class UsageTracker:
    """Running totals for the whole run, for the report's cost section."""

    calls: int = 0
    cached_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    per_model: dict[str, dict[str, int]] = field(default_factory=dict)

    def record(self, completion: Completion) -> None:
        self.calls += 1
        if completion.from_cache:
            self.cached_calls += 1
            return
        self.input_tokens += completion.input_tokens
        self.output_tokens += completion.output_tokens
        bucket = self.per_model.setdefault(
            completion.model, {"input_tokens": 0, "output_tokens": 0, "calls": 0}
        )
        bucket["input_tokens"] += completion.input_tokens
        bucket["output_tokens"] += completion.output_tokens
        bucket["calls"] += 1

    def cost_usd(self, pricing: dict[str, dict[str, float]] | None = None) -> float | None:
        """Total cost, or ``None`` when a price for a model used is unknown."""
        pricing = load_pricing() if pricing is None else pricing
        if not pricing:
            return None
        total = 0.0
        for model, counts in self.per_model.items():
            prices = pricing.get(model)
            if prices is None:
                return None
            total += counts["input_tokens"] / 1e6 * prices["input_usd_per_mtok"]
            total += counts["output_tokens"] / 1e6 * prices["output_usd_per_mtok"]
        return round(total, 4)

    def summary(self) -> dict:
        cost = self.cost_usd()
        return {
            "calls": self.calls,
            "cached_calls": self.cached_calls,
            "billed_calls": self.calls - self.cached_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.input_tokens + self.output_tokens,
            "per_model": self.per_model,
            "cost_usd": cost,
            "cost_note": (
                "computed from agents/pricing.json"
                if cost is not None
                else "unknown: agents/pricing.json is missing a price for a model used"
            ),
        }


# --------------------------------------------------------------------------
# Implementations
# --------------------------------------------------------------------------

class AnthropicClient:
    """Calls the Claude API (R1)."""

    def __init__(self, model: str | None = None, api_key: str | None = None) -> None:
        from anthropic import Anthropic  # imported here so offline use needs no key

        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Copy .env.example to .env and put "
                "your key there, or pass api_key explicitly. Never commit .env."
            )
        self.model = model or os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
        self._client = Anthropic(api_key=key)

    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> Completion:
        message = self._client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(
            block.text for block in message.content if getattr(block, "type", "") == "text"
        )
        return Completion(
            text=text,
            model=self.model,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
        )


class CachingClient:
    """Wraps a client and stores every response on disk.

    The cache key is a hash of everything that can change the answer: model,
    system prompt, user prompt, max_tokens and temperature. Changing any of
    them produces a different key, so a stale answer is never served.
    """

    def __init__(self, inner: LLMClient, cache_dir: Path = DEFAULT_CACHE) -> None:
        self.inner = inner
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _key(model: str, system: str, user: str, max_tokens: int, temperature: float) -> str:
        blob = json.dumps(
            {
                "model": model,
                "system": system,
                "user": user,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]

    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> Completion:
        model = getattr(self.inner, "model", "unknown")
        path = self.cache_dir / f"{self._key(model, system, user, max_tokens, temperature)}.json"

        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            return Completion(
                text=data["text"],
                model=data["model"],
                input_tokens=data["input_tokens"],
                output_tokens=data["output_tokens"],
                from_cache=True,
            )

        completion = self.inner.complete(
            system=system, user=user, max_tokens=max_tokens, temperature=temperature
        )
        path.write_text(
            json.dumps(
                {
                    "text": completion.text,
                    "model": completion.model,
                    "input_tokens": completion.input_tokens,
                    "output_tokens": completion.output_tokens,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return completion


class ScriptedClient:
    """A client that returns prepared answers. For tests only.

    It exists so the rewriter, the fact checker, the human checkpoint and the
    evaluation harness can all be tested without a key, without a network and
    without cost, including the cases that are hard to provoke with a real
    model: an empty answer, invalid JSON, a dropped deadline.
    """

    def __init__(self, answers: list[str] | dict[str, str], model: str = "scripted") -> None:
        self.answers = answers
        self.model = model
        self.calls: list[dict] = []
        self._index = 0

    def complete(
        self,
        *,
        system: str,
        user: str,
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> Completion:
        self.calls.append({"system": system, "user": user, "max_tokens": max_tokens})

        if isinstance(self.answers, dict):
            text = next(
                (v for k, v in self.answers.items() if k in user),
                self.answers.get("__default__", ""),
            )
        else:
            if self._index >= len(self.answers):
                raise AssertionError(
                    f"ScriptedClient ran out of answers after {self._index} calls"
                )
            text = self.answers[self._index]
            self._index += 1

        return Completion(
            text=text,
            model=self.model,
            input_tokens=len(user) // 4,
            output_tokens=len(text) // 4,
        )
