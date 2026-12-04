# tests/test_api.py
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import api.main as main
from storage import reset_storage_cache

JOB = str(uuid.uuid4())


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    reset_storage_cache()
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")
    (tmp_path / "uploads").mkdir()
    with TestClient(main.app) as c:
        yield c
    reset_storage_cache()


def _run(**kw):
    base = {"job_id": JOB, "status": "DONE", "final_result": {"report_warnings": ["w"]}}
    return {**base, **kw}


def test_runs_shape(client, monkeypatch):
    row = {"job_id": JOB, "source_file": "a.csv", "objective": "o", "status": "DONE",
           "started_at": datetime(2026, 1, 1, tzinfo=timezone.utc), "ended_at": None,
           "duration_seconds": 3.5, "total_tokens": 10, "cost_usd": 0.1, "error_code": None, "has_report": True}
    monkeypatch.setattr(main, "list_runs", lambda limit, offset, status: ([row], 1))
    r = client.get("/runs?limit=5")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1 and body["limit"] == 5 and body["offset"] == 0
    item = body["items"][0]
    assert item["started_at"].startswith("2026-01-01") and item["has_report"] is True
    assert client.get("/runs?limit=0").status_code == 400
    assert client.get("/runs?limit=101").status_code == 400


def test_stats(client, monkeypatch):
    stats = {"total_runs": 0, "done_runs": 0, "failed_runs": 0, "running_runs": 0, "success_rate": None,
             "avg_duration_seconds": None, "avg_cost_usd": None, "avg_total_tokens": None, "cost_tracked_runs": 0}
    monkeypatch.setattr(main, "get_stats", lambda: stats)
    assert client.get("/stats").json() == stats


def test_bad_job_id_400(client):
    for path in ("/result/nope", "/reports/nope", "/reports/nope/pdf", "/runs/nope/logs", "/events/nope"):
        assert client.get(path).status_code == 400


def test_report_unknown_run_404(client, monkeypatch):
    monkeypatch.setattr(main, "get_run", lambda job_id: None)
    assert client.get(f"/reports/{JOB}").status_code == 404


def test_pdf_missing_404(client, monkeypatch):
    monkeypatch.setattr(main, "get_run", lambda job_id: _run())
    assert client.get(f"/reports/{JOB}/pdf").status_code == 404


def test_pdf_served_and_download_header(client, monkeypatch):
    monkeypatch.setattr(main, "get_run", lambda job_id: _run())
    main.get_storage().put_bytes(f"{JOB}/report.pdf", b"%PDF-1.4 test", "application/pdf")
    r = client.get(f"/reports/{JOB}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    r = client.get(f"/reports/{JOB}/pdf?download=1")
    assert r.headers["content-disposition"] == f'attachment; filename="datamind-report-{JOB[:8]}.pdf"'


def test_report_info_and_charts(client, monkeypatch):
    monkeypatch.setattr(main, "get_run", lambda job_id: _run())
    st = main.get_storage()
    st.put_bytes(f"{JOB}/report.pdf", b"%PDF", "application/pdf")
    st.put_bytes(f"{JOB}/report.json", b'{"title": "T"}', "application/json")
    st.put_bytes(f"{JOB}/charts/chart_a.png", b"png", "image/png")
    body = client.get(f"/reports/{JOB}").json()
    assert body["pdf_url"].endswith(f"/reports/{JOB}/pdf")
    assert body["html_url"] is None
    assert body["report"] == {"title": "T"}
    assert body["charts"][0]["name"] == "chart_a.png"
    assert body["warnings"] == ["w"]
    assert client.get(f"/reports/{JOB}/charts/chart_a.png").content == b"png"
    assert client.get(f"/reports/{JOB}/charts/bad.exe").status_code == 400


class _FakeAsync:
    def __init__(self, state, result):
        self.state, self.result = state, result


def test_result_success_but_failed(client, monkeypatch):
    res = {"status": "FAILED", "error": "boom", "error_code": "MAX_RETRIES"}
    monkeypatch.setattr(main, "AsyncResult", lambda *a, **k: _FakeAsync("SUCCESS", res))
    monkeypatch.setattr(main, "get_run", lambda job_id: None)
    body = client.get(f"/result/{JOB}").json()
    assert body["status"] == "FAILED" and body["error"] == "boom" and body["result"] == res


def test_result_pending_db_wins(client, monkeypatch):
    monkeypatch.setattr(main, "AsyncResult", lambda *a, **k: _FakeAsync("PENDING", None))
    final = {"status": "DONE", "plan": "p", "summary": "s"}
    monkeypatch.setattr(main, "get_run", lambda job_id: _run(final_result=final))
    body = client.get(f"/result/{JOB}").json()
    assert body["status"] == "DONE" and body["result"] == final


def test_result_failure_prefers_db_error(client, monkeypatch):
    monkeypatch.setattr(main, "AsyncResult", lambda *a, **k: _FakeAsync("FAILURE", RuntimeError("[X] y")))
    monkeypatch.setattr(main, "get_run", lambda job_id: _run(status="FAILED", final_result={"error": "db err"}))
    body = client.get(f"/result/{JOB}").json()
    assert body["status"] == "FAILED" and body["error"] == "db err"


def test_analyse_validates_and_enqueues(client, monkeypatch):
    calls = {}
    monkeypatch.setattr(main.run_analysis_task, "apply_async",
                        lambda args, task_id: calls.update(args=args, task_id=task_id))
    r = client.post("/analyse/", data={"objective": "o"}, files={"file": ("../evil.exe", b"x")})
    assert r.status_code == 400
    r = client.post("/analyse/", data={"objective": "o"}, files={"file": ("../data.csv", b"a,b\n1,2")})
    assert r.status_code == 200
    assert r.json()["job_id"] == calls["task_id"]
    assert calls["args"][2] == "data.csv"
    assert main.get_storage().exists(f"{calls['task_id']}/input/data.csv")
