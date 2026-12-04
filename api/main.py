# api/main.py
import json
import logging
import os
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import (
    FastAPI,
    UploadFile,
    File,
    Form,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, Response
from celery.result import AsyncResult
import redis as sync_redis
import redis.asyncio as aioredis

from celery_app import celery_app
from tasks import run_analysis_task
from db import get_run, get_run_logs, get_stats, init_db, list_runs
from storage import get_storage

log = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
ALLOWED_EXTENSIONS = {".csv", ".json", ".xlsx"}
JOB_ID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
CHART_NAME_RE = re.compile(r"^[\w.-]+\.(png|jpe?g|svg)$", re.IGNORECASE)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Migrations au démarrage : un échec ne doit pas empêcher l'API de démarrer
    try:
        init_db()
    except Exception as e:
        log.error("init_db a échoué: %s", e)
    yield


app = FastAPI(title="DataMind AI", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("FRONTEND_ORIGINS", "http://localhost:3000").split(",") if o.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)


def _check_job_id(job_id: str) -> str:
    if not JOB_ID_RE.match(job_id):
        raise HTTPException(status_code=400, detail="invalid job_id")
    return job_id


def _redis_sync():
    return sync_redis.Redis.from_url(REDIS_URL)


@app.post("/analyse/")
async def analyse(
    objective: str = Form(...),
    file: UploadFile = File(...),
):
    safe = Path(file.filename or "").name
    if Path(safe).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported file type: expected .csv, .json or .xlsx")

    job_id = str(uuid.uuid4())
    job_dir = UPLOAD_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    file_path = job_dir / safe
    with file_path.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    # Copie dans le storage : best-effort, n'empêche pas le lancement du job
    try:
        get_storage().put_file(f"{job_id}/input/{safe}", file_path, "application/octet-stream")
    except Exception as e:
        log.warning("Copie de l'entrée dans le storage échouée: %s", e)

    run_analysis_task.apply_async(args=[objective, str(file_path), safe], task_id=job_id)
    return {"job_id": job_id}


@app.get("/result/{job_id}")
async def result(job_id: str):
    _check_job_id(job_id)
    task_result = AsyncResult(job_id, app=celery_app)
    state = task_result.state

    status_map = {
        "PENDING": "PENDING",
        "STARTED": "RUNNING",
        "SUCCESS": "DONE",
        "FAILURE": "FAILED",
        "RETRY": "RUNNING",
    }
    status = status_map.get(state, state)
    response = {"job_id": job_id, "status": status, "result": None, "error": None}

    db_run = None
    try:
        db_run = get_run(job_id)
    except Exception as e:
        log.warning("get_run a échoué: %s", e)

    if state == "SUCCESS":
        res = task_result.result
        response["result"] = res
        if isinstance(res, dict) and res.get("status") == "FAILED":
            response["status"] = "FAILED"
            response["error"] = res.get("error")
    elif state == "FAILURE":
        db_error = ((db_run or {}).get("final_result") or {}).get("error")
        response["error"] = db_error or str(task_result.result)
    elif state == "PENDING" and db_run and db_run.get("status") in ("DONE", "FAILED"):
        # Résultat Celery expiré ou absent : la base fait foi
        final = db_run.get("final_result")
        response["status"] = db_run["status"]
        response["result"] = final if isinstance(final, dict) and "plan" in final else None
        if db_run["status"] == "FAILED":
            response["error"] = (final or {}).get("error") if isinstance(final, dict) else None
    elif state == "PENDING" and db_run and db_run.get("status") == "RUNNING":
        response["status"] = "RUNNING"

    return response


@app.get("/events/{job_id}")
async def get_events(job_id: str):
    """Retourne l'historique complet des événements déjà publiés pour ce job,
    pour permettre à une page rechargée en cours de route de reconstruire
    l'état déjà atteint avant de s'abonner au flux WebSocket en direct."""
    _check_job_id(job_id)
    r = _redis_sync()
    raw_events = r.lrange(f"job-history:{job_id}", 0, -1)
    return {"events": [json.loads(e) for e in raw_events]}


def _iso(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


@app.get("/runs")
async def runs(limit: int = 20, offset: int = 0, status: str | None = None):
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 100")
    if offset < 0:
        raise HTTPException(status_code=400, detail="offset must be >= 0")
    rows, total = list_runs(limit=limit, offset=offset, status=status)
    items = []
    for r in rows:
        items.append({
            "job_id": r["job_id"],
            "source_file": r.get("source_file"),
            "objective": r.get("objective"),
            "status": r.get("status"),
            "started_at": _iso(r.get("started_at")),
            "ended_at": _iso(r.get("ended_at")),
            "duration_seconds": r.get("duration_seconds"),
            "total_tokens": r.get("total_tokens"),
            "cost_usd": r.get("cost_usd"),
            "error_code": r.get("error_code"),
            "has_report": bool(r.get("has_report")),
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.get("/stats")
async def stats():
    return get_stats()


@app.get("/runs/{job_id}/logs")
async def runs_logs(job_id: str):
    _check_job_id(job_id)
    data = get_run_logs(job_id)
    if data is None:
        raise HTTPException(status_code=404, detail="run not found")
    return data


# ---------- Rapports ----------

def _require_run(job_id: str) -> dict:
    _check_job_id(job_id)
    run = get_run(job_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


def _artifact_url(request: Request, job_id: str, key: str, route: str) -> str | None:
    """URL absolue d'un artefact : SAS Azure si disponible, sinon route de l'API."""
    storage = get_storage()
    if not storage.exists(key):
        return None
    signed = storage.signed_url(key)
    return signed or (str(request.base_url).rstrip("/") + route)


@app.get("/reports/{job_id}")
async def report_info(job_id: str, request: Request):
    run = _require_run(job_id)
    final = run.get("final_result") if isinstance(run.get("final_result"), dict) else {}
    storage = get_storage()

    report = None
    json_key = f"{job_id}/report.json"
    if storage.exists(json_key):
        try:
            report = json.loads(storage.get_bytes(json_key))
        except Exception:
            report = None
    if report is None:
        report = final.get("report")

    charts = []
    for key in storage.list(f"{job_id}/charts/"):
        name = key.rsplit("/", 1)[-1]
        if CHART_NAME_RE.match(name):
            url = storage.signed_url(key) or (
                str(request.base_url).rstrip("/") + f"/reports/{job_id}/charts/{name}"
            )
            charts.append({"name": name, "url": url})

    return {
        "job_id": job_id,
        "status": run.get("status"),
        "pdf_url": _artifact_url(request, job_id, f"{job_id}/report.pdf", f"/reports/{job_id}/pdf"),
        "html_url": _artifact_url(request, job_id, f"{job_id}/report.html", f"/reports/{job_id}/html"),
        "report": report,
        "charts": charts,
        "warnings": final.get("report_warnings") or [],
    }


@app.get("/reports/{job_id}/pdf")
async def report_pdf(job_id: str, download: int = 0):
    _require_run(job_id)
    key = f"{job_id}/report.pdf"
    storage = get_storage()
    if not storage.exists(key):
        raise HTTPException(status_code=404, detail="report not available")
    disposition = "attachment" if download else "inline"
    filename = f'datamind-report-{job_id[:8]}.pdf'
    local = storage.local_path(key)
    if local is not None:
        return FileResponse(
            local,
            media_type="application/pdf",
            headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
        )
    url = storage.signed_url(key)
    if url:
        return RedirectResponse(url, status_code=307)
    return Response(
        storage.get_bytes(key),
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
    )


@app.get("/reports/{job_id}/html")
async def report_html(job_id: str):
    _require_run(job_id)
    key = f"{job_id}/report.html"
    storage = get_storage()
    if not storage.exists(key):
        raise HTTPException(status_code=404, detail="report not available")
    return Response(storage.get_bytes(key), media_type="text/html; charset=utf-8")


@app.get("/reports/{job_id}/charts/{name}")
async def report_chart(job_id: str, name: str):
    _require_run(job_id)
    if not CHART_NAME_RE.match(name):
        raise HTTPException(status_code=400, detail="invalid chart name")
    key = f"{job_id}/charts/{name}"
    storage = get_storage()
    if not storage.exists(key):
        raise HTTPException(status_code=404, detail="chart not found")
    media = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "svg": "image/svg+xml"}[
        name.rsplit(".", 1)[-1].lower()
    ]
    local = storage.local_path(key)
    if local is not None:
        return FileResponse(local, media_type=media)
    url = storage.signed_url(key)
    if url:
        return RedirectResponse(url, status_code=307)
    return Response(storage.get_bytes(key), media_type=media)


@app.websocket("/stream/{job_id}")
async def stream(websocket: WebSocket, job_id: str):
    await websocket.accept()
    r = aioredis.Redis.from_url(REDIS_URL)
    pubsub = r.pubsub()
    channel = f"job:{job_id}"
    await pubsub.subscribe(channel)

    try:
        async for message in pubsub.listen():
            if message["type"] == "message":
                await websocket.send_text(message["data"].decode())
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(channel)
        await r.close()
