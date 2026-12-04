import importlib
import sys


def test_import_without_env(monkeypatch):
    for k in ["AZURE_OPENAI_EMBEDDING_ENDPOINT", "AZURE_OPENAI_EMBEDDING_API_KEY", "AZURE_OPENAI_API_KEY"]:
        monkeypatch.delenv(k, raising=False)
    sys.modules.pop("embeddings", None)
    mod = importlib.import_module("embeddings")
    assert callable(mod.embed_text)
    assert hasattr(mod, "_get_client")
