# tests/fakes.py
"""Faux agents et faux sandbox pour les tests."""


class FakeAgent:
    def __init__(self, name, replies, usage_per_call=None):
        self.name = name
        self.replies = list(replies)
        self.usage_per_call = usage_per_call  # (prompt, completion) ou None
        self.system_message = f"Agent {name}"
        self.calls = []
        self._prompt = 0
        self._completion = 0

    def generate_reply(self, messages=None, **kwargs):
        self.calls.append(messages)
        if self.usage_per_call:
            self._prompt += self.usage_per_call[0]
            self._completion += self.usage_per_call[1]
        if len(self.replies) > 1:
            return self.replies.pop(0)
        return self.replies[0] if self.replies else ""

    def get_total_usage(self):
        if not self.usage_per_call:
            return None
        return {
            "total_cost": 0,
            "gpt-4o": {
                "cost": 0,
                "prompt_tokens": self._prompt,
                "completion_tokens": self._completion,
                "total_tokens": self._prompt + self._completion,
            },
        }


class ScriptedSandbox:
    """Callable rejouant des résultats prédéfinis (le dernier est répété)."""

    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def __call__(self, code, input_file_path=None, **kwargs):
        self.calls.append({"code": code, "input_file_path": input_file_path, **kwargs})
        res = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        base = {"stdout": "", "stderr": "", "returncode": 0, "error_code": None,
                "artifacts": [], "duration_ms": 1, "container_name": "fake"}
        return {**base, **res}
