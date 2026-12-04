import context_manager as cm


def test_no_truncation_under_limit(monkeypatch):
    monkeypatch.setattr(cm, "TOKEN_LIMIT", 1000)
    out, trunc = cm.enforce_token_budget("bonjour")
    assert out == "bonjour" and trunc is False


def test_truncation_keeps_head_and_tail(monkeypatch):
    monkeypatch.setattr(cm, "TOKEN_LIMIT", 50)
    text = "DEBUT " + "mot " * 500 + " FIN"
    out, trunc = cm.enforce_token_budget(text)
    assert trunc is True
    assert "tronqué" in out
    assert out.startswith("DEBUT")
    assert out.rstrip().endswith("FIN")


def test_fallback_without_tiktoken(monkeypatch):
    monkeypatch.setattr(cm, "_encoding", lambda: None)
    assert cm.count_tokens("a" * 40) == 10
    assert "tronqué" in cm.truncate_to_tokens("a" * 400, 10)
