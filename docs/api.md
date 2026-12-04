# API

Référence de toutes les routes de `api/main.py`. Les formes de réponse ci-dessous ont été relevées sur une API réelle (uvicorn + Redis + PostgreSQL) alimentée par un run simulé avec de faux agents ; les cas qui dépendent d'un vrai LLM ou d'Azure ne sont pas vérifiés.

Retour : [README](../README.md) · Voir aussi : [Architecture](architecture.md#protocole-dévénements), [Base de données](database.md), [Configuration](configuration.md)

## Sommaire

- [Généralités](#généralités)
- [Résumé des routes](#résumé-des-routes)
- [POST /analyse/](#post-analyse)
- [GET /result/{job_id}](#get-resultjob_id)
- [GET /events/{job_id}](#get-eventsjob_id)
- [GET /runs](#get-runs)
- [GET /stats](#get-stats)
- [GET /runs/{job_id}/logs](#get-runsjob_idlogs)
- [GET /reports/{job_id}](#get-reportsjob_id)
- [GET /reports/{job_id}/pdf](#get-reportsjob_idpdf)
- [GET /reports/{job_id}/html](#get-reportsjob_idhtml)
- [GET /reports/{job_id}/charts/{name}](#get-reportsjob_idchartsname)
- [WebSocket /stream/{job_id}](#websocket-streamjob_id)
- [Forme du résultat d'un run](#forme-du-résultat-dun-run)

## Généralités

- URL de base en local : `http://localhost:8000`. Swagger interactif fourni par FastAPI : `http://localhost:8000/docs`.
- Aucune authentification.
- CORS : origines de `FRONTEND_ORIGINS` (défaut `http://localhost:3000`), toutes méthodes et en-têtes.
- `job_id` : UUID. Toutes les routes avec `{job_id}` (sauf le WebSocket) valident le format ; un format invalide renvoie `400 {"detail": "invalid job_id"}`.
- Erreurs de validation FastAPI (champ manquant, `limit` non entier) : `422` avec le corps standard `{"detail": [{"type", "loc", "msg", "input"}]}`.
- Les routes de rapport n'acceptent que `GET` (un `HEAD` renvoie `405`).
- Exemples PowerShell : sous Windows PowerShell 5.1, `curl` est un alias de `Invoke-WebRequest` ; utilisez `curl.exe` pour les envois multipart. `Invoke-RestMethod -Form` n'existe qu'en PowerShell 7+.

## Résumé des routes

| Méthode | Route | Rôle | Réponses |
|---|---|---|---|
| POST | `/analyse/` | Lance une analyse | 200, 400, 422 |
| GET | `/result/{job_id}` | État et résultat | 200, 400 |
| GET | `/events/{job_id}` | Historique d'événements (Redis) | 200, 400 |
| GET | `/runs` | Liste paginée | 200, 400, 422 |
| GET | `/stats` | Statistiques agrégées | 200 |
| GET | `/runs/{job_id}/logs` | Run + journal des agents | 200, 400, 404 |
| GET | `/reports/{job_id}` | Rapport structuré, URLs, graphiques | 200, 400, 404 |
| GET | `/reports/{job_id}/pdf` | PDF | 200, 307, 400, 404 |
| GET | `/reports/{job_id}/html` | HTML de repli | 200, 400, 404 |
| GET | `/reports/{job_id}/charts/{name}` | Image d'un graphique | 200, 307, 400, 404 |
| WS | `/stream/{job_id}` | Événements en direct | |

## POST /analyse/

Lance une analyse. Corps `multipart/form-data` :

| Champ | Type | Obligatoire | Validation |
|---|---|---|---|
| `objective` | texte | oui (sinon 422) | aucune autre (une chaîne vide est acceptée par l'API ; le frontend l'interdit) |
| `file` | fichier | oui (sinon 422) | extension (insensible à la casse) dans `.csv`, `.json`, `.xlsx` ; le nom est réduit à son nom de base (`../x.csv` devient `x.csv`) |

Aucune limite de taille côté API (le frontend limite à 50 Mo).

Effets : génère un `job_id` (UUID v4), écrit `uploads/{job_id}/{fichier}`, tente une copie dans le storage (`{job_id}/input/{fichier}`, erreur seulement journalisée), puis `run_analysis_task.apply_async(args=[objective, chemin, nom], task_id=job_id)`.

Réponse `200` :

```json
{"job_id": "388a0f4e-a73d-4d34-8064-4eb166891dd5"}
```

Erreur `400` (extension) :

```json
{"detail": "Unsupported file type: expected .csv, .json or .xlsx"}
```

Si Redis est injoignable au moment de `apply_async`, l'exception n'est pas gérée (réponse `500`).

```bash
# macOS / Linux
curl -s -X POST http://localhost:8000/analyse/ \
  -F "objective=Analyse les ventes par produit et signale les anomalies" \
  -F "file=@ventes.csv"
```

```powershell
# Windows PowerShell 5.1 ou 7+
curl.exe -s -X POST http://localhost:8000/analyse/ `
  -F "objective=Analyse les ventes par produit et signale les anomalies" `
  -F "file=@ventes.csv"

# PowerShell 7+ uniquement
$r = Invoke-RestMethod -Method Post -Uri http://localhost:8000/analyse/ `
  -Form @{ objective = "Analyse les ventes par produit"; file = Get-Item .\ventes.csv }
$r.job_id
```

## GET /result/{job_id}

État du job, avec le résultat complet une fois terminé. Aucune erreur 404 : un `job_id` inconnu renvoie `PENDING`.

Réponse `200` :

```json
{"job_id": "…", "status": "PENDING | RUNNING | DONE | FAILED", "result": null, "error": null}
```

Règles (état Celery, puis base) :

| État Celery | `status` | `result` / `error` |
|---|---|---|
| `STARTED`, `RETRY` | `RUNNING` | `null` / `null` |
| `SUCCESS` | `DONE`, sauf si `result.status == "FAILED"` : alors `FAILED` et `error = result.error` | `result` = [résultat du run](#forme-du-résultat-dun-run) |
| `FAILURE` (erreur fatale) | `FAILED` | `error` = `final_result.error` lu en base, sinon `str(exception)` Celery |
| `PENDING` et ligne en base `DONE` ou `FAILED` (résultat Celery expiré ou absent) | statut de la base | `result` = `final_result` si c'est un résultat complet (contient `plan`), sinon `null` ; `error` pour `FAILED` |
| `PENDING` et ligne en base `RUNNING` | `RUNNING` | `null` |
| `PENDING` sans ligne | `PENDING` | `null` |

Exemple réel d'un run échoué sur erreur LLM (résultat Celery expiré, base seule) :

```json
{"job_id": "e5efe8b0-ad70-4d3e-8ef7-4321e1345a37", "status": "FAILED", "result": null, "error": "Connection error."}
```

```bash
curl -s http://localhost:8000/result/$JOB_ID
```

```powershell
Invoke-RestMethod "http://localhost:8000/result/$jobId"
```

## GET /events/{job_id}

Historique complet des événements déjà publiés (liste Redis `job-history:{job_id}`, TTL 1 h renouvelé à chaque événement). Ne vérifie pas l'existence du job : un job inconnu ou expiré donne une liste vide. Si Redis est arrêté, la route répond `500`.

```json
{"events": [
  {"agent": "PLANNER", "status": "running", "seq": 1, "ts": 1796388109.03},
  {"agent": "PLANNER", "status": "done", "content": "1. Lire\n2. Agréger", "seq": 2, "ts": 1796388109.06}
]}
```

Toutes les formes d'événements sont décrites dans [architecture.md](architecture.md#protocole-dévénements).

```bash
curl -s http://localhost:8000/events/$JOB_ID
```

```powershell
(Invoke-RestMethod "http://localhost:8000/events/$jobId").events | Select-Object seq, agent, status
```

## GET /runs

Liste paginée, du plus récent au plus ancien (`ORDER BY started_at DESC`), sans `final_result`.

| Paramètre | Type | Défaut | Validation |
|---|---|---|---|
| `limit` | entier | 20 | 1 à 100, sinon `400 {"detail": "limit must be between 1 and 100"}` |
| `offset` | entier | 0 | >= 0, sinon `400 {"detail": "offset must be >= 0"}` |
| `status` | texte | aucun | **non validé** : toute valeur est acceptée (une valeur inconnue donne une liste vide). Valeurs réelles : `RUNNING`, `DONE`, `FAILED` |

Réponse `200` (exemple réel) :

```json
{
  "items": [
    {
      "job_id": "e5efe8b0-ad70-4d3e-8ef7-4321e1345a37",
      "source_file": "s.csv",
      "objective": "moyenne de a",
      "status": "FAILED",
      "started_at": "2026-12-04T12:26:57.219087+00:00",
      "ended_at": "2026-12-04T12:26:59.793874+00:00",
      "duration_seconds": 2.574787,
      "total_tokens": 0,
      "cost_usd": null,
      "error_code": "LLM_ERROR",
      "has_report": false
    }
  ],
  "total": 2,
  "limit": 20,
  "offset": 0
}
```

`has_report` vaut vrai si `final_result.report_pdf` existe : un run dont seul le HTML a pu être produit a donc `has_report = false`. `ended_at`, `duration_seconds` valent `null` tant que le run n'est pas terminé. `total` tient compte du filtre `status`.

```bash
curl -s "http://localhost:8000/runs?limit=5&offset=0&status=DONE"
```

```powershell
(Invoke-RestMethod "http://localhost:8000/runs?limit=5&status=DONE").items
```

## GET /stats

Statistiques en une requête SQL. Les moyennes ne portent que sur les runs terminés (`DONE` ou `FAILED`) ; `null` s'il n'y en a pas.

```json
{
  "total_runs": 2,
  "done_runs": 0,
  "failed_runs": 2,
  "running_runs": 0,
  "success_rate": 0.0,
  "avg_duration_seconds": 2.7896845,
  "avg_cost_usd": null,
  "avg_total_tokens": 0.0,
  "cost_tracked_runs": 0
}
```

`success_rate = done / (done + failed)` (fraction entre 0 et 1) ou `null` sans run terminé. `avg_total_tokens` inclut les runs à 0 token (échec LLM avant tout appel réussi).

```bash
curl -s http://localhost:8000/stats
```

```powershell
Invoke-RestMethod http://localhost:8000/stats
```

## GET /runs/{job_id}/logs

La ligne `runs` complète et le journal des agents. `404 {"detail": "run not found"}` si le run n'existe pas.

```json
{
  "run": {
    "job_id": "e5efe8b0-ad70-4d3e-8ef7-4321e1345a37",
    "source_file": "s.csv",
    "objective": "moyenne de a",
    "status": "FAILED",
    "started_at": "2026-12-04T12:26:57.219087+00:00",
    "ended_at": "2026-12-04T12:26:59.793874+00:00",
    "total_tokens": 0,
    "final_result": {"error": "Connection error.", "details": {"agent": "Planner"}, "error_code": "LLM_ERROR"},
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "cost_usd": null,
    "tokens_source": null,
    "error_code": "LLM_ERROR"
  },
  "logs": [
    {
      "id": 3,
      "job_id": "e5efe8b0-ad70-4d3e-8ef7-4321e1345a37",
      "agent_name": "SYSTEM",
      "message_type": "warning",
      "content": "pgvector similarity search failed: Connection error.",
      "tokens_used": null,
      "created_at": "2026-12-04T12:26:58.528247+00:00",
      "prompt_tokens": null,
      "completion_tokens": null,
      "cost_usd": null,
      "duration_ms": null
    }
  ]
}
```

`logs` est trié par `created_at` croissant. `message_type` : `done`, `skipped`, `context`, `warning`. `final_result` est, pour un run terminé normalement, le [résultat complet](#forme-du-résultat-dun-run) ; pour une erreur fatale, `{"error", "error_code", "details"}`.

```bash
curl -s http://localhost:8000/runs/$JOB_ID/logs
```

```powershell
$logs = Invoke-RestMethod "http://localhost:8000/runs/$jobId/logs"
$logs.logs | Select-Object agent_name, message_type, tokens_used, duration_ms
```

## GET /reports/{job_id}

Rapport structuré et URLs. `404 {"detail": "run not found"}` si le run n'existe pas. Un run sans rapport répond `200` avec des champs vides.

```json
{
  "job_id": "388a0f4e-a73d-4d34-8064-4eb166891dd5",
  "status": "DONE",
  "pdf_url": "http://localhost:8000/reports/388a0f4e-a73d-4d34-8064-4eb166891dd5/pdf",
  "html_url": "http://localhost:8000/reports/388a0f4e-a73d-4d34-8064-4eb166891dd5/html",
  "report": { "title": "Ventes par produit", "executive_summary": "…", "status": "success", "metrics": [], "tables": [], "charts": [], "risk_factors": [], "conclusions": [], "limitations": [] },
  "charts": [
    {"name": "chart_ventes.png", "url": "http://localhost:8000/reports/388a0f4e-a73d-4d34-8064-4eb166891dd5/charts/chart_ventes.png"}
  ],
  "warnings": []
}
```

- `pdf_url` / `html_url` : `null` si le fichier n'existe pas dans le storage ; sinon URL SAS Azure si le backend en fournit une, sinon URL absolue de l'API (construite depuis l'URL de la requête).
- `report` : lu dans `{job_id}/report.json`, sinon dans `final_result.report`, sinon `null`. Schéma : [agents.md](agents.md#schéma-reporterreport).
- `charts` : liste des fichiers du préfixe `{job_id}/charts/` dont le nom respecte `^[\w.-]+\.(png|jpe?g|svg)$`.
- `warnings` : `final_result.report_warnings` (par exemple « PDF indisponible (WeasyPrint/GTK manquant) — rapport HTML disponible »).

```bash
curl -s http://localhost:8000/reports/$JOB_ID
```

```powershell
Invoke-RestMethod "http://localhost:8000/reports/$jobId"
```

## GET /reports/{job_id}/pdf

| Paramètre | Type | Défaut | Effet |
|---|---|---|---|
| `download` | entier | 0 | `1` : `Content-Disposition: attachment; filename="datamind-report-<8 premiers caractères du job_id>.pdf"` ; sinon `inline` avec le même nom |

Réponses : `200 application/pdf` (stockage local : fichier servi directement) ; `307` vers l'URL SAS (Azure) ; `404 {"detail": "run not found"}` ; `404 {"detail": "report not available"}` si aucun PDF n'a été produit.

```bash
curl -s -o rapport.pdf "http://localhost:8000/reports/$JOB_ID/pdf?download=1"
```

```powershell
Invoke-WebRequest "http://localhost:8000/reports/$jobId/pdf?download=1" -OutFile rapport.pdf
```

## GET /reports/{job_id}/html

Rapport HTML autonome (graphiques en base64). Réponse `200 text/html; charset=utf-8`, `404 {"detail": "report not available"}` s'il n'existe pas. Toujours produit quand la génération du rapport a réussi, avec ou sans PDF.

```bash
curl -s "http://localhost:8000/reports/$JOB_ID/html" -o rapport.html
```

## GET /reports/{job_id}/charts/{name}

`name` doit respecter `^[\w.-]+\.(png|jpe?g|svg)$` (sinon `400 {"detail": "invalid chart name"}`). Réponses : `200` avec le type `image/png`, `image/jpeg` ou `image/svg+xml` ; `307` vers l'URL SAS (Azure) ; `404 {"detail": "chart not found"}`.

```bash
curl -s -o chart.png "http://localhost:8000/reports/$JOB_ID/charts/chart_ventes.png"
```

## WebSocket /stream/{job_id}

Relais du canal Redis `job:{job_id}` : chaque message texte est un événement JSON (avec `seq` et `ts`, voir [architecture.md](architecture.md#protocole-dévénements)).

- Aucun historique n'est envoyé à la connexion ; pour rattraper les événements manquants, appeler `GET /events/{job_id}` et dédupliquer par `seq` (ce que fait le frontend).
- Le `job_id` n'est pas validé et le serveur ne ferme pas la connexion après `PIPELINE_DONE` : c'est au client de se déconnecter.
- Il faut le paquet `websockets` côté serveur (présent dans `requirements.txt`) ; sans lui, uvicorn répond `404` à la tentative de connexion.

Client Python (vérifié contre une vraie instance) :

```python
import asyncio, json, sys
import websockets

async def main(job_id):
    async with websockets.connect(f"ws://localhost:8000/stream/{job_id}") as ws:
        async for raw in ws:
            evt = json.loads(raw)
            print(evt.get("seq"), evt.get("agent") or evt.get("event"), evt.get("status"))
            if evt.get("event") in ("PIPELINE_DONE", "PIPELINE_FAILED"):
                break

asyncio.run(main(sys.argv[1]))
```

Client navigateur (console des outils de développement) :

```javascript
const ws = new WebSocket(`ws://localhost:8000/stream/${jobId}`);
ws.onmessage = (m) => console.log(JSON.parse(m.data));
```

## Forme du résultat d'un run

Le champ `result` de `/result/{job_id}`, l'événement `PIPELINE_DONE` et la colonne `runs.final_result` ont la même forme :

```json
{
  "status": "DONE | FAILED",
  "error": null,
  "error_code": null,
  "plan": "…",
  "code": "…",
  "attempts": 0,
  "sandbox_result": {
    "stdout": "…", "stderr": "", "returncode": 0, "error_code": null,
    "artifacts": ["chart_ventes.png"], "duration_ms": 850
  },
  "summary": "<report.executive_summary>",
  "report": { "…": "ReporterReport" },
  "charts": ["chart_ventes.png"],
  "report_pdf": "{job_id}/report.pdf",
  "report_html": "{job_id}/report.html",
  "report_warnings": [],
  "usage": {
    "prompt_tokens": 240, "completion_tokens": 241, "total_tokens": 481,
    "cost_usd": 0.00301, "source": "api | estimated | mixed"
  }
}
```

- `attempts` : nombre de tentatives **échouées** (0 si le premier script a réussi).
- `error`, `error_code` : renseignés si `status` vaut `FAILED` (codes dans [agents.md](agents.md#codes-derreur)).
- `report_pdf` vaut `null` si le PDF n'a pas pu être produit ; `report_html` vaut `null` si la génération du rapport a levé une exception.
- `usage.cost_usd` vaut `null` si les prix ne sont pas configurés ; `usage.source` vaut `null` si aucun appel LLM n'a abouti.
- Les valeurs `sandbox_result.returncode` peuvent valoir `-1` (timeout, Docker introuvable) ou `null` si aucune exécution n'a eu lieu.
