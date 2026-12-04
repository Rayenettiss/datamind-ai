# tasks.py
from celery_app import celery_app
from agents.errors import PipelineError
from agents.pipeline import run_pipeline
from db import create_run, finish_run
from events import publish_event


@celery_app.task(bind=True, name="run_analysis_task")
def run_analysis_task(self, objective: str, file_path: str, filename: str):
    job_id = self.request.id
    create_run(job_id, filename, objective)
    try:
        return run_pipeline(objective, file_path=file_path, filename=filename, job_id=job_id)
    except PipelineError as e:
        finish_run(job_id, "FAILED", e.to_dict(), e.code)
        publish_event(job_id, {"event": "PIPELINE_FAILED", "error_code": e.code, "error": e.message})
        # Exception simple : les exceptions personnalisées se sérialisent mal dans Celery
        raise RuntimeError(f"[{e.code}] {e.message}") from None
    except Exception as e:
        err = PipelineError("INTERNAL_ERROR", str(e))
        finish_run(job_id, "FAILED", err.to_dict(), err.code)
        publish_event(job_id, {"event": "PIPELINE_FAILED", "error_code": err.code, "error": err.message})
        raise RuntimeError(f"[{err.code}] {err.message}") from None
