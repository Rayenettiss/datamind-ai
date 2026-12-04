import json
from unittest.mock import MagicMock

import events


def _fake(monkeypatch):
    r = MagicMock()
    r.incr.return_value = 7
    pipe = MagicMock()
    r.pipeline.return_value = pipe
    monkeypatch.setattr(events, "redis_client", r)
    return r, pipe


def test_publish_adds_seq_and_ts(monkeypatch):
    r, pipe = _fake(monkeypatch)
    assert events.publish_event("job1", {"agent": "X"}) == 7
    r.pipeline.assert_called_once_with(transaction=True)
    payload = json.loads(pipe.rpush.call_args[0][1])
    assert payload["seq"] == 7 and "ts" in payload and payload["agent"] == "X"
    expires = {c[0][0]: c[0][1] for c in pipe.expire.call_args_list}
    assert expires == {"job-history:job1": 3600, "job-seq:job1": 3600}
    pipe.publish.assert_called_once()
    pipe.execute.assert_called_once()


def test_publish_error_returns_minus_one(monkeypatch):
    r, pipe = _fake(monkeypatch)
    pipe.execute.side_effect = RuntimeError("redis down")
    assert events.publish_event("job1", {}) == -1


def test_non_serializable_default_str(monkeypatch):
    from pathlib import Path
    r, pipe = _fake(monkeypatch)
    assert events.publish_event("j", {"p": Path("/x")}) == 7
