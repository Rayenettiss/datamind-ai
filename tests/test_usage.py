# tests/test_usage.py
import pytest

from agents.errors import PipelineError
from agents.usage import UsageTracker


class GrowingAgent:
    name = "A"
    system_message = "sys"

    def __init__(self, with_usage=True, reply="réponse"):
        self.with_usage = with_usage
        self.reply = reply
        self.p = self.c = 0

    def generate_reply(self, messages=None):
        self.p += 100
        self.c += 50
        return self.reply

    def get_total_usage(self):
        if not self.with_usage:
            return None
        return {"total_cost": 0, "gpt-4o": {"prompt_tokens": self.p, "completion_tokens": self.c, "total_tokens": self.p + self.c}}


def test_api_usage_delta():
    tr = UsageTracker(price_in_per_1m=2.5, price_out_per_1m=10.0)
    agent = GrowingAgent()
    for _ in range(2):
        text, u = tr.call(agent, [{"role": "user", "content": "hi"}])
        assert (u.prompt_tokens, u.completion_tokens, u.source) == (100, 50, "api")
    t = tr.totals
    assert t["prompt_tokens"] == 200 and t["completion_tokens"] == 100 and t["total_tokens"] == 300
    assert t["source"] == "api"
    assert t["cost_usd"] == pytest.approx(200 / 1e6 * 2.5 + 100 / 1e6 * 10.0)


def test_estimated_without_usage():
    tr = UsageTracker(price_in_per_1m=1.0, price_out_per_1m=1.0)
    text, u = tr.call(GrowingAgent(with_usage=False), [{"role": "user", "content": "bonjour le monde"}])
    assert text == "réponse"
    assert u.source == "estimated" and u.total_tokens > 0


def test_mixed_source():
    tr = UsageTracker()
    tr.call(GrowingAgent(), [{"role": "user", "content": "a"}])
    tr.call(GrowingAgent(with_usage=False), [{"role": "user", "content": "a"}])
    assert tr.totals["source"] == "mixed"


def test_prices_from_env(monkeypatch):
    monkeypatch.setenv("LLM_PRICE_INPUT_PER_1M", "1")
    monkeypatch.setenv("LLM_PRICE_OUTPUT_PER_1M", "2")
    tr = UsageTracker()
    tr.call(GrowingAgent(), [{"role": "user", "content": "a"}])
    assert tr.totals["cost_usd"] == pytest.approx(100 / 1e6 * 1 + 50 / 1e6 * 2)


def test_empty_price_gives_none_cost(monkeypatch):
    monkeypatch.setenv("LLM_PRICE_INPUT_PER_1M", "")
    tr = UsageTracker()
    tr.call(GrowingAgent(), [{"role": "user", "content": "a"}])
    assert tr.totals["cost_usd"] is None


def test_reply_shapes_and_error():
    tr = UsageTracker()

    class DictAgent(GrowingAgent):
        def generate_reply(self, messages=None):
            return {"content": "x TERMINATE"}

    class NoneAgent(GrowingAgent):
        def generate_reply(self, messages=None):
            return None

    class Boom(GrowingAgent):
        def generate_reply(self, messages=None):
            raise RuntimeError("down")

    assert tr.call(DictAgent(), [])[0] == "x TERMINATE"  # TERMINATE conservé
    assert tr.call(NoneAgent(), [])[0] == ""
    with pytest.raises(PipelineError) as ei:
        tr.call(Boom(), [])
    assert ei.value.code == "LLM_ERROR"


def test_empty_totals():
    t = UsageTracker().totals
    assert t["total_tokens"] == 0 and t["source"] is None
