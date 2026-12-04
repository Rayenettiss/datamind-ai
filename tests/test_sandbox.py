import shutil
import subprocess
from types import SimpleNamespace

import pytest

from sandbox import run_in_sandbox as sb


def _cp(stdout="", stderr="", rc=0):
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=rc)


class Recorder:
    def __init__(self, run_handler):
        self.calls = []
        self.handler = run_handler

    def __call__(self, cmd, *a, **kw):
        self.calls.append(cmd)
        return self.handler(cmd, **kw)


def _install(monkeypatch, handler):
    rec = Recorder(handler)
    monkeypatch.setattr(subprocess, "run", rec)
    return rec


def _is(cmd, verb):
    return cmd[:2] == ["docker", verb]


def test_timeout_kills_container(monkeypatch):
    def h(cmd, **kw):
        if _is(cmd, "run"):
            raise subprocess.TimeoutExpired(cmd, 1)
        return _cp()
    rec = _install(monkeypatch, h)
    r = sb.run_in_sandbox("print(1)", timeout=1)
    assert r["error_code"] == "TIMEOUT" and r["returncode"] == -1
    assert any(_is(c, "kill") for c in rec.calls)
    assert any(c[:3] == ["docker", "rm", "-f"] for c in rec.calls)


def test_oom_137(monkeypatch):
    _install(monkeypatch, lambda cmd, **kw: _cp(rc=137) if _is(cmd, "run") else _cp())
    r = sb.run_in_sandbox("print(1)")
    assert r["error_code"] == "OOM" and "OOM" in r["stderr"]


def test_oom_via_inspect(monkeypatch):
    def h(cmd, **kw):
        if _is(cmd, "run"):
            return _cp(rc=1, stderr="Killed")
        if _is(cmd, "inspect"):
            return _cp(stdout="true\n")
        return _cp()
    _install(monkeypatch, h)
    assert sb.run_in_sandbox("print(1)")["error_code"] == "OOM"


def test_docker_missing(monkeypatch):
    def h(cmd, **kw):
        if _is(cmd, "run"):
            raise FileNotFoundError("docker")
        return _cp()
    _install(monkeypatch, h)
    assert sb.run_in_sandbox("print(1)")["error_code"] == "DOCKER_UNAVAILABLE"


def test_image_missing(monkeypatch):
    _install(monkeypatch, lambda cmd, **kw: _cp(rc=125, stderr="Unable to find image 'x'") if _is(cmd, "run") else _cp())
    assert sb.run_in_sandbox("print(1)")["error_code"] == "IMAGE_MISSING"


def test_daemon_down(monkeypatch):
    _install(monkeypatch, lambda cmd, **kw: _cp(rc=125, stderr="Cannot connect to the Docker daemon") if _is(cmd, "run") else _cp())
    assert sb.run_in_sandbox("print(1)")["error_code"] == "DOCKER_UNAVAILABLE"


def test_missing_import_without_docker(monkeypatch):
    monkeypatch.setattr(sb, "ALLOW_PIP", False)
    rec = _install(monkeypatch, lambda cmd, **kw: _cp())
    r = sb.run_in_sandbox("import tensorflow")
    assert r["error_code"] == "MISSING_MODULE" and r["returncode"] == 1
    assert "No module named 'tensorflow'" in r["stderr"]
    assert rec.calls == []


def test_runtime_modulenotfound(monkeypatch):
    _install(monkeypatch, lambda cmd, **kw: _cp(rc=1, stderr="ModuleNotFoundError: x") if _is(cmd, "run") else _cp())
    assert sb.run_in_sandbox("print(1)")["error_code"] == "MISSING_MODULE"


def test_flags_and_rm(monkeypatch):
    rec = _install(monkeypatch, lambda cmd, **kw: _cp(stdout="ok"))
    r = sb.run_in_sandbox("print(1)", job_id="abcdef123456")
    run = next(c for c in rec.calls if _is(c, "run"))
    assert "--rm" not in run and "--network" in run and "none" in run
    assert "--pids-limit" in run and "datamind=sandbox" in run
    assert r["container_name"].startswith("datamind-abcdef12-")
    assert any(c[:3] == ["docker", "rm", "-f"] and c[3] == r["container_name"] for c in rec.calls)


def test_artifacts_copied(monkeypatch, tmp_path):
    def h(cmd, **kw):
        if _is(cmd, "run"):
            vol = cmd[cmd.index("-v") + 1].split(":/workspace")[0]
            import pathlib
            pathlib.Path(vol, "chart a b.png").write_bytes(b"png")
            pathlib.Path(vol, "notes.txt").write_text("x")
        return _cp()
    _install(monkeypatch, h)
    out = tmp_path / "arts"
    r = sb.run_in_sandbox("print(1)", artifacts_dir=out)
    assert r["artifacts"] == ["chart_a_b.png"]
    assert (out / "chart_a_b.png").exists() and not (out / "notes.txt").exists()


@pytest.mark.skipif(not (shutil.which("docker") and __import__("os").getenv("DATAMIND_REAL_DOCKER") == "1"),
                    reason="test Docker réel : définir DATAMIND_REAL_DOCKER=1 (démon + image requis)")
def test_real_docker():
    r = sb.run_in_sandbox("print('hello')")
    assert r["returncode"] == 0 and "hello" in r["stdout"]
