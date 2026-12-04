# agents/pipeline.py
import logging
from datetime import datetime
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv

from agents.planner import build_planner
from agents.executor import build_executor
from agents.critic import build_critic
from agents.reporter import build_reporter
from sandbox.run_in_sandbox import run_in_sandbox
from events import publish_event
from db import (
    create_run,
    finish_run,
    log_agent_message,
    save_plan_embedding,
    search_similar_plans,
    update_run_usage,
)
from context_manager import enforce_token_budget, truncate_to_tokens
from embeddings import embed_text
from agents.errors import PipelineError
from agents.usage import UsageTracker
from agents.loop_guard import LoopGuard
from reports.schema import parse_reporter_output
from reports.builder import build_and_store_report
from storage import get_storage

log = logging.getLogger(__name__)

SIMILARITY_THRESHOLD = float(os.getenv("PLAN_SIMILARITY_THRESHOLD", "0.75"))

load_dotenv()


def build_llm_config():
    return {
        "config_list": [
            {
                "model": os.getenv("AZURE_OPENAI_DEPLOYMENT"),
                "api_key": os.getenv("AZURE_OPENAI_API_KEY"),
                "base_url": os.getenv("AZURE_OPENAI_ENDPOINT"),
                "api_type": "openai",
            }
        ],
        "temperature": 0,
    }


def extract_code(message: str) -> str:
    match = re.search(r"```python\s*(.*?)```", message, re.DOTALL)
    if match:
        return match.group(1).strip()
    return message.strip()


def _strip_terminate(text: str) -> str:
    return re.sub(r"\s*TERMINATE\s*$", "", text or "").strip()


def _guard_failure(job_id: str, reason: str) -> None:
    """Publie et journalise l'avertissement d'une boucle détectée par le LoopGuard."""
    publish_event(job_id, {"agent": "SYSTEM", "status": "warning", "content": reason})
    log_agent_message(job_id, "SYSTEM", "warning", reason)


def _budgeted(job_id: str, agent_label: str, prompt: str) -> str:
    """Applique le budget de tokens et signale toute troncature."""
    prompt, was_truncated = enforce_token_budget(prompt)
    if was_truncated:
        publish_event(job_id, {"agent": agent_label, "status": "warning", "content": "Prompt truncated — exceeded token budget."})
        log_agent_message(job_id, agent_label, "warning", "Prompt truncated before sending — exceeded token budget.")
    return prompt


def _log_done(job_id: str, agent: str, content: str, usage) -> None:
    log_agent_message(
        job_id, agent, "done", content,
        tokens_used=usage.total_tokens,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        cost_usd=usage.cost_usd,
        duration_ms=usage.duration_ms,
    )


def _save_usage(job_id: str, tracker: UsageTracker) -> None:
    t = tracker.totals
    try:
        update_run_usage(
            job_id,
            total_tokens=t["total_tokens"],
            prompt_tokens=t["prompt_tokens"],
            completion_tokens=t["completion_tokens"],
            cost_usd=t["cost_usd"],
            tokens_source=t["source"],
        )
    except Exception as e:  # le suivi d'usage ne doit jamais faire échouer un run
        log.warning("update_run_usage a échoué: %s", e)


def _error_message(error_code: str | None, guard_reason: str | None, sandbox_result: dict | None) -> str | None:
    if error_code is None:
        return None
    if error_code == "AGENT_LOOP" and guard_reason:
        return guard_reason
    stderr = (sandbox_result or {}).get("stderr") or ""
    tail = stderr.strip()[-500:]
    labels = {
        "SANDBOX_TIMEOUT": "Le script a dépassé le temps d'exécution maximal.",
        "SANDBOX_OOM": "Le script a dépassé la limite mémoire.",
        "MAX_RETRIES": "Nombre maximal de tentatives atteint sans exécution réussie.",
        "EXECUTION_FAILED": "L'exécution du script a échoué.",
    }
    label = labels.get(error_code, "L'analyse a échoué.")
    return f"{label} {tail}".strip()


def run_pipeline(objective: str, file_path: str, filename: str, job_id: str, max_retries: int = 5) -> dict:
    tracker = UsageTracker()
    guard = LoopGuard()
    # Répertoire de travail temporaire (artefacts des tentatives) — nettoyé en fin de run
    work_dir = Path(tempfile.mkdtemp(prefix=f"datamind-{job_id}-"))
    usage_saved = False
    try:
        result = _run_pipeline_inner(
            objective, file_path, filename, job_id, max_retries, tracker, guard, work_dir
        )
        _save_usage(job_id, tracker)
        usage_saved = True
        finish_run(job_id, result["status"], result, result["error_code"])
        publish_event(job_id, {"event": "PIPELINE_DONE", "status": result["status"], "result": result})
        return result
    finally:
        if not usage_saved:
            _save_usage(job_id, tracker)
        shutil.rmtree(work_dir, ignore_errors=True)


def _run_pipeline_inner(objective, file_path, filename, job_id, max_retries, tracker, guard, work_dir) -> dict:
    t0 = time.monotonic()
    llm_config = build_llm_config()

    planner = build_planner(llm_config)
    executor = build_executor(llm_config)
    critic = build_critic(llm_config)
    reporter = build_reporter(llm_config)

    publish_event(job_id, {"agent": "PLANNER", "status": "running"})

    similar_plans = []
    try:
        objective_embedding = embed_text(objective)
        similar_plans = search_similar_plans(
            objective_embedding, top_k=3, similarity_threshold=SIMILARITY_THRESHOLD
        )
    except Exception as e:
        # Un échec de la mémoire long terme ne doit jamais bloquer le Planner —
        # on continue simplement sans few-shot context.
        log_agent_message(job_id, "SYSTEM", "warning", f"pgvector similarity search failed: {e}")

    planner_prompt = objective
    if similar_plans:
        few_shot = "\n\n".join(
            f"Objectif similaire passé : {p['objective']}\n"
            f"Plan utilisé :\n{p['plan_text']}\n"
            f"Résumé du résultat :\n{p['summary_text']}"
            for p in similar_plans
        )
        planner_prompt = (
            f"Voici {len(similar_plans)} run(s) passé(s) sur des objectifs similaires, "
            f"à utiliser comme référence si pertinent (adapte, ne recopie pas aveuglément) :\n\n"
            f"{few_shot}\n\n---\n\nNouvel objectif : {objective}"
        )
        publish_event(job_id, {
            "agent": "PLANNER", "status": "context",
            "content": f"{len(similar_plans)} plan(s) similaire(s) trouvé(s) et injecté(s) en contexte."
        })
        log_agent_message(
            job_id, "PLANNER", "context",
            f"{len(similar_plans)} plan(s) similaire(s) injecté(s) (seuil={SIMILARITY_THRESHOLD})."
        )

    plan, usage = tracker.call(planner, [{"role": "user", "content": planner_prompt}])
    publish_event(job_id, {"agent": "PLANNER", "status": "done", "content": plan})
    _log_done(job_id, "PLANNER", plan, usage)

    publish_event(job_id, {"agent": "EXECUTOR", "status": "running"})
    executor_prompt = _budgeted(
        job_id, "EXECUTOR",
        f"Objectif : {objective}\n\n"
        f"Nom du fichier : {filename}\n\n"
        f"Plan :\n{plan}\n\n"
        f"Écris le script Python correspondant.",
    )
    executor_text, exec_usage = tracker.call(executor, [{"role": "user", "content": executor_prompt}])
    code = extract_code(executor_text)

    sandbox_result = None
    attempt = 0          # nombre de tentatives échouées
    guard_reason = None  # renseigné si le LoopGuard coupe la boucle
    charts_dir: Path | None = None

    if guard.check("code", code):
        guard_reason = guard.reason

    while guard_reason is None and attempt < max_retries:
        attempt_dir = work_dir / f"attempt_{attempt + 1}"
        attempt_dir.mkdir(parents=True, exist_ok=True)
        charts_dir = attempt_dir
        sandbox_result = run_in_sandbox(
            code, input_file_path=file_path, artifacts_dir=str(attempt_dir), job_id=job_id
        )

        sb_code = sandbox_result.get("error_code")
        if sb_code == "DOCKER_UNAVAILABLE":
            raise PipelineError("DOCKER_UNAVAILABLE", sandbox_result.get("stderr") or "Docker indisponible")
        if sb_code == "IMAGE_MISSING":
            raise PipelineError("SANDBOX_IMAGE_MISSING", sandbox_result.get("stderr") or "Image sandbox absente")

        if sandbox_result["returncode"] == 0:
            publish_event(job_id, {"agent": "EXECUTOR", "status": "done", "content": code, "attempts": attempt})
            _log_done(job_id, "EXECUTOR", code, exec_usage)
            if attempt == 0:
                publish_event(job_id, {"agent": "CRITIC", "status": "skipped"})
                log_agent_message(job_id, "CRITIC", "skipped", "Not needed — the script succeeded on the first try.")
            break

        attempt += 1

        # Timeout/OOM ont leurs propres codes d'erreur : pas de détection de boucle sur leur stderr
        if sb_code not in ("TIMEOUT", "OOM") and guard.check("error", sandbox_result.get("stderr") or ""):
            guard_reason = guard.reason
            break

        publish_event(job_id, {"agent": "CRITIC", "status": "running"})
        critic_prompt = _budgeted(
            job_id, "CRITIC",
            f"Le script suivant a échoué :\n\n{code}\n\nErreur :\n{sandbox_result['stderr']}",
        )
        critic_feedback, critic_usage = tracker.call(critic, [{"role": "user", "content": critic_prompt}])
        publish_event(job_id, {"agent": "CRITIC", "status": "done", "content": critic_feedback, "attempts": attempt})
        _log_done(job_id, "CRITIC", critic_feedback, critic_usage)
        if "TERMINATE" in critic_feedback:
            break
        if guard.check("critic", critic_feedback):
            guard_reason = guard.reason
            break

        publish_event(job_id, {"agent": "EXECUTOR", "status": "running"})
        fix_prompt = _budgeted(
            job_id, "EXECUTOR",
            f"Voici le feedback du Critic :\n{critic_feedback}\n\n"
            f"Rappel : le fichier de données s'appelle exactement '{filename}' "
            f"et est déjà présent dans le répertoire de travail.\n\n"
            f"Corrige le script :\n{code}",
        )
        executor_text, exec_usage = tracker.call(executor, [{"role": "user", "content": fix_prompt}])
        code = extract_code(executor_text)
        if guard.check("code", code):
            guard_reason = guard.reason
            break

    if guard_reason:
        _guard_failure(job_id, guard_reason)

    # --- Statut final et code d'erreur (priorité : boucle > timeout/OOM > max retries > échec) ---
    succeeded = bool(sandbox_result and sandbox_result.get("returncode") == 0)
    error_code = None
    if not succeeded:
        sb_code = (sandbox_result or {}).get("error_code")
        if guard_reason:
            error_code = "AGENT_LOOP"
        elif sb_code == "TIMEOUT":
            error_code = "SANDBOX_TIMEOUT"
        elif sb_code == "OOM":
            error_code = "SANDBOX_OOM"
        elif attempt >= max_retries:
            error_code = "MAX_RETRIES"
        else:
            error_code = "EXECUTION_FAILED"
    status = "DONE" if succeeded else "FAILED"
    error = _error_message(error_code, guard_reason, sandbox_result)

    # --- Reporter (s'exécute même en cas d'échec) ---
    publish_event(job_id, {"agent": "REPORTER", "status": "running"})
    chart_files = [
        f for f in ((sandbox_result or {}).get("artifacts") or [])
        if charts_dir and (charts_dir / f).is_file()
    ]
    stdout = truncate_to_tokens((sandbox_result or {}).get("stdout") or "", 20_000) if sandbox_result else "Aucune exécution"
    stderr = truncate_to_tokens((sandbox_result or {}).get("stderr") or "", 5_000) if sandbox_result else ""
    reporter_prompt = _budgeted(
        job_id, "REPORTER",
        f"Objectif : {objective}\n\n"
        f"Plan :\n{plan}\n\n"
        f"Résultat de l'exécution (stdout) :\n{stdout}\n\n"
        f"Erreurs éventuelles (stderr) :\n{stderr}\n\n"
        f"Fichiers graphiques disponibles : {chart_files}\n"
        f"Statut final : {status}\n"
        f"Code d'erreur : {error_code or 'aucun'}\n"
        f"Nombre de tentatives échouées : {attempt}\n",
    )
    fallback_status = "success" if succeeded else "failure"
    try:
        reporter_text, rep_usage = tracker.call(reporter, [{"role": "user", "content": reporter_prompt}])
        reporter_text = _strip_terminate(reporter_text)
        report, report_warnings = parse_reporter_output(reporter_text, chart_files, fallback_status)
        _log_done(job_id, "REPORTER", report["executive_summary"], rep_usage)
    except PipelineError as e:
        # Le Reporter ne doit pas faire perdre le résultat de l'exécution
        report, report_warnings = parse_reporter_output("", chart_files, fallback_status)
        report["executive_summary"] = f"Le Reporter n'a pas pu produire de synthèse ({e.message})."
        report_warnings.append(f"Erreur LLM du Reporter : {e.message}")
        log_agent_message(job_id, "REPORTER", "warning", report_warnings[-1])

    storage = get_storage()
    report_pdf = report_html = None
    try:
        for name in chart_files:
            storage.put_file(f"{job_id}/charts/{name}", charts_dir / name, "image/png")
        run_meta = {
            "job_id": job_id,
            "objective": objective,
            "source_file": filename,
            "date": None,
            "duration": None,  # renseigné ci-dessous
            "attempts": attempt,
            "error_code": error_code,
            "plan": plan,
            "code": code,
            **{k: v for k, v in tracker.totals.items() if k in ("prompt_tokens", "completion_tokens", "total_tokens", "cost_usd")},
        }
        run_meta["date"] = datetime.now().strftime("%d/%m/%Y %H:%M")
        run_meta["duration"] = f"{int(time.monotonic() - t0)} s"
        built = build_and_store_report(job_id, run_meta, report, charts_dir, storage)
        report_pdf, report_html = built["report_pdf"], built["report_html"]
        report_warnings.extend(built["warnings"])
    except Exception as e:  # la génération du rapport ne fait jamais échouer le run
        log.warning("Génération du rapport échouée: %s", e)
        report_warnings.append(f"Génération du rapport échouée : {e}")

    summary = report["executive_summary"]
    publish_event(job_id, {
        "agent": "REPORTER", "status": "done", "content": summary,
        "report_available": bool(report_pdf or report_html),
    })

    totals = tracker.totals
    result = {
        "status": status,
        "error": error,
        "error_code": error_code,
        "plan": plan,
        "code": code,
        "attempts": attempt,
        "sandbox_result": {
            "stdout": (sandbox_result or {}).get("stdout", ""),
            "stderr": (sandbox_result or {}).get("stderr", ""),
            "returncode": (sandbox_result or {}).get("returncode"),
            "error_code": (sandbox_result or {}).get("error_code"),
            "artifacts": list((sandbox_result or {}).get("artifacts") or []),
            "duration_ms": (sandbox_result or {}).get("duration_ms"),
        },
        "summary": summary,
        "report": report,
        "charts": chart_files,
        "report_pdf": report_pdf,
        "report_html": report_html,
        "report_warnings": report_warnings,
        "usage": {
            "prompt_tokens": totals["prompt_tokens"],
            "completion_tokens": totals["completion_tokens"],
            "total_tokens": totals["total_tokens"],
            "cost_usd": totals["cost_usd"],
            "source": totals["source"],
        },
    }

    # Mémoire long terme : n'indexer que les runs réellement réussis, pour ne pas
    # polluer les futures suggestions du Planner avec des plans qui ont échoué.
    if succeeded:
        try:
            plan_embedding = embed_text(f"{plan}\n\n{summary}")
            save_plan_embedding(job_id, objective, plan, summary, plan_embedding)
        except Exception as e:
            # Un échec d'embedding ne doit jamais faire échouer un run par ailleurs réussi.
            log_agent_message(job_id, "SYSTEM", "warning", f"pgvector embedding failed: {e}")

    return result
