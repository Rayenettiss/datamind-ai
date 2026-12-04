# agents/usage.py
"""Suivi de la consommation de tokens / coût des appels LLM.

On lit d'abord les compteurs d'AG2 (`get_total_usage`) ; s'ils sont absents ou
nuls, on estime avec tiktoken (source "estimated"). Aucun chiffre n'est inventé :
le coût vaut None si les prix ne sont pas configurés."""
import os
import time
from dataclasses import dataclass

from agents.errors import PipelineError
from context_manager import count_tokens


@dataclass
class CallUsage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float | None
    duration_ms: int
    source: str  # "api" | "estimated"


def _price_from_env(name: str, default: str) -> float | None:
    raw = os.getenv(name, default)
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _snapshot(agent) -> tuple[int, int]:
    """Somme (prompt, completion) des compteurs cumulés de l'agent."""
    getter = getattr(agent, "get_total_usage", None)
    if not callable(getter):
        return 0, 0
    try:
        usage = getter()
    except Exception:
        return 0, 0
    if not isinstance(usage, dict):
        return 0, 0
    prompt = completion = 0
    for value in usage.values():
        if isinstance(value, dict):
            prompt += int(value.get("prompt_tokens") or 0)
            completion += int(value.get("completion_tokens") or 0)
    return prompt, completion


def _content(reply) -> str:
    if reply is None:
        return ""
    if isinstance(reply, str):
        return reply
    if isinstance(reply, dict):
        return reply.get("content") or ""
    return str(reply)


class UsageTracker:
    def __init__(self, price_in_per_1m: float | None = None, price_out_per_1m: float | None = None):
        if price_in_per_1m is None:
            price_in_per_1m = _price_from_env("LLM_PRICE_INPUT_PER_1M", "2.50")
        if price_out_per_1m is None:
            price_out_per_1m = _price_from_env("LLM_PRICE_OUTPUT_PER_1M", "10.00")
        self.price_in = price_in_per_1m
        self.price_out = price_out_per_1m
        self.calls: list[CallUsage] = []

    def _cost(self, prompt: int, completion: int) -> float | None:
        if self.price_in is None or self.price_out is None:
            return None
        return prompt / 1_000_000 * self.price_in + completion / 1_000_000 * self.price_out

    def call(self, agent, messages: list[dict]) -> tuple[str, CallUsage]:
        before = _snapshot(agent)
        start = time.perf_counter()
        try:
            reply = agent.generate_reply(messages=messages)
        except PipelineError:
            raise
        except Exception as e:
            raise PipelineError("LLM_ERROR", str(e), {"agent": getattr(agent, "name", "?")}) from e
        duration_ms = int((time.perf_counter() - start) * 1000)
        text = _content(reply)

        after = _snapshot(agent)
        prompt = max(0, after[0] - before[0])
        completion = max(0, after[1] - before[1])
        source = "api"
        if prompt + completion == 0:
            source = "estimated"
            system = getattr(agent, "system_message", "") or ""
            prompt_text = str(system) + "\n" + "\n".join(_content(m) for m in messages)
            prompt = count_tokens(prompt_text)
            completion = count_tokens(text)

        usage = CallUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=prompt + completion,
            cost_usd=self._cost(prompt, completion),
            duration_ms=duration_ms,
            source=source,
        )
        self.calls.append(usage)
        return text, usage

    @property
    def totals(self) -> dict:
        prompt = sum(c.prompt_tokens for c in self.calls)
        completion = sum(c.completion_tokens for c in self.calls)
        costs = [c.cost_usd for c in self.calls]
        cost = None if (not costs or any(c is None for c in costs)) else sum(costs)
        sources = {c.source for c in self.calls}
        if not sources:
            source = None
        elif len(sources) == 1:
            source = sources.pop()
        else:
            source = "mixed"
        return {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion,
            "cost_usd": cost,
            "source": source,
        }
