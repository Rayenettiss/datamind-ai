# tests/test_storage.py
import uuid

import pytest

from storage import get_storage, reset_storage_cache
from storage.base import validate_key
from storage.local import LocalStorage

JOB = str(uuid.uuid4())


def test_round_trip_and_no_tmp(tmp_path):
    st = LocalStorage(str(tmp_path))
    key = f"{JOB}/report.pdf"
    assert st.put_bytes(key, b"%PDF-x", "application/pdf") == key
    assert st.exists(key)
    assert st.get_bytes(key) == b"%PDF-x"
    assert st.local_path(key).read_bytes() == b"%PDF-x"
    assert st.signed_url(key) is None
    assert st.list(f"{JOB}/") == [key]
    assert not list(tmp_path.rglob("*.tmp"))


def test_put_file(tmp_path):
    src = tmp_path / "src.png"
    src.write_bytes(b"png")
    st = LocalStorage(str(tmp_path / "root"))
    st.put_file(f"{JOB}/charts/c.png", src, "image/png")
    assert st.get_bytes(f"{JOB}/charts/c.png") == b"png"


@pytest.mark.parametrize("bad", [
    f"{JOB}/../etc/passwd", "/abs/path", f"{JOB}\\x", "nouuid/file.txt", "", "C:/win",
])
def test_traversal_rejected(tmp_path, bad):
    st = LocalStorage(str(tmp_path))
    with pytest.raises(ValueError):
        st.put_bytes(bad, b"x", "text/plain")
    with pytest.raises(ValueError):
        validate_key(bad)


def test_azure_not_chosen_without_env(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("STORAGE_BACKEND", "azure")
    monkeypatch.delenv("AZURE_STORAGE_CONNECTION_STRING", raising=False)
    reset_storage_cache()
    try:
        assert isinstance(get_storage(), LocalStorage)
    finally:
        reset_storage_cache()
