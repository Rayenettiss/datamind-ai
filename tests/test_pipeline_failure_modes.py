# tests/test_pipeline_failure_modes.py
"""Scénarios d'échec du pipeline avec agents, sandbox, Redis et DB simulés."""
import json

import pytest

import agents.pipeline as pipeline
import context_manager
import reports.pdf_report as pdf_report
from agents.errors import PipelineError
from storage import reset_storage_cache
from tests.fakes import FakeAgent, ScriptedSandbox

CODE = "```python\nprint('ok')\n```"
REPORT_JSON = json.dumps({
    "title": "Rapport test",
    "executive_summary": "Analyse terminée. Les résultats sont cohérents.",
    "status": "success",
    "metrics": [{"name": "lignes", "value": 10, "unit": None, "context": None}],
    "tables": [], "charts": [],
    "risk_factors": [{"factor": "Valeurs manquantes", "description": "Quelques NA",
                      "impact": "negative"}],
    "conclusions": ["OK"], "limitations": [],
})
REPORT_REPLY = f"```json\n{REPORT_JSON}\n```"


class Ctx:
    pass


@pytest.fixture
def env(monkeypatch, tmp_path):
    ctx = Ctx()
    ctx.events, ctx.logs, ctx.finished, ctx.usage = [], [], [], []
    ctx.planner = FakeAgent("Planner", ["1. Lire le fichier\n2. Calculer"])
    ctx.executor = FakeAgent("Executor", [CODE])
    ctx.critic = FakeAgent("Critic", ["Corrige la colonne."])
    ctx.reporter = FakeAgent("Reporter", [REPORT_REPLY])
    ctx.sandbox = ScriptedSandbox([{"stdout": "résultat", "returncode": 0}])

    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    reset_storage_cache()

    P = pipeline
    monkeypatch.setattr(P, "build_planner", lambda cfg: ctx.planner)
    monkeypatch.setattr(P, "build_executor", lambda cfg: ctx.executor)
    monkeypatch.setattr(P, "build_critic", lambda cfg: ctx.critic)
    monkeypatch.setattr(P, "build_reporter", lambda cfg: ctx.reporter)
    monkeypatch.setattr(P, "run_in_sandbox", lambda *a, **k: ctx.sandbox(*a, **k))
    monkeypatch.setattr(P, "publish_event", lambda job_id, ev: ctx.events.append(ev) or len(ctx.events))
    monkeypatch.setattr(P, "log_agent_message", lambda *a, **k: ctx.logs.append((a, k)))
    monkeypatch.setattr(P, "finish_run", lambda *a, **k: ctx.finished.append((a, k)))
    monkeypatch.setattr(P, "update_run_usage", lambda *a, **k: ctx.usage.append((a, k)))
    monkeypatch.setattr(P, "save_plan_embedding", lambda *a, **k: None)
    monkeypatch.setattr(P, "search_similar_plans", lambda *a, **k: [])
    monkeypatch.setattr(P, "embed_text", lambda t: [0.0] * 3)
    monkeypatch.setattr(pdf_report, "html_to_pdf", lambda html: b"%PDF-fake")
    yield ctx
    reset_storage_cache()


def run(ctx, max_retries=5):
    return pipeline.run_pipeline("Analyser les ventes", "/nonexistent/data.csv", "data.csv",
                                 "11111111-2222-3333-4444-555555555555", max_retries=max_retries)


def agent_events(ctx, agent, status):
    return [e for e in ctx.events if e.get("agent") == agent and e.get("status") == status]


def test_happy_path(env):
    r = run(env)
    assert r["status"] == "DONE"
    assert agent_events(env, "CRITIC", "skipped")
    assert r["report_pdf"]
    assert r["summary"].startswith("Analyse terminée")
    assert r["usage"]["total_tokens"] > 0
    assert r["usage"]["source"] == "estimated"
    assert env.usage and env.finished
    done = [e for e in env.events if e.get("event") == "PIPELINE_DONE"]
    assert done and done[-1]["status"] == "DONE"


def test_identical_code_twice_is_loop(env):
    env.sandbox = ScriptedSandbox([{"stderr": "KeyError: 'x'", "returncode": 1}])
    # le Critic répond, l'Executor régénère toujours le même code
    r = run(env, max_retries=5)
    assert r["status"] == "FAILED"
    assert r["error_code"] == "AGENT_LOOP"
    assert len(env.sandbox.calls) < 5
    assert any(e.get("agent") == "SYSTEM" and e.get("status") == "warning" for e in env.events)


def test_timeout_every_attempt(env):
    env.executor = FakeAgent("Executor", [f"```python\nprint({i})\n```" for i in range(10)])
    env.critic = FakeAgent("Critic", [f"Diagnostic {i}" for i in range(10)])
    env.sandbox = ScriptedSandbox([
        {"stderr": f"timeout {i}", "returncode": -1, "error_code": "TIMEOUT"} for i in range(3)])
    # stderr distincts : sinon le LoopGuard (3 erreurs identiques) répond AGENT_LOOP
    r = run(env, max_retries=3)
    assert r["status"] == "FAILED"
    assert r["error_code"] == "SANDBOX_TIMEOUT"
    assert r["report_pdf"] and r["report"]


def test_docker_unavailable_raises(env):
    env.sandbox = ScriptedSandbox([{"stderr": "no docker", "returncode": -1,
                                    "error_code": "DOCKER_UNAVAILABLE"}])
    with pytest.raises(PipelineError) as ei:
        run(env)
    assert ei.value.code == "DOCKER_UNAVAILABLE"


def test_context_overflow_warns(env, monkeypatch):
    monkeypatch.setattr(context_manager, "TOKEN_LIMIT", 200)
    env.planner = FakeAgent("Planner", ["étape détaillée " * 2000])
    run(env)
    warnings = [e for e in env.events if e.get("status") == "warning"
                and "truncated" in str(e.get("content", "")).lower()]
    assert warnings


def test_reporter_non_json_fallback(env):
    env.reporter = FakeAgent("Reporter", ["Voici un résumé sans JSON."])
    r = run(env)
    assert r["status"] == "DONE"
    assert r["report"]["executive_summary"].startswith("Voici un résumé")
    assert any("schéma JSON" in w for w in r["report_warnings"])


def test_weasyprint_unavailable(env, monkeypatch):
    def boom(html):
        raise pdf_report.ReportRenderingUnavailable("GTK manquant")
    monkeypatch.setattr(pdf_report, "html_to_pdf", boom)
    r = run(env)
    assert r["report_pdf"] is None
    assert r["report_html"]
    assert r["status"] == "DONE"
