# DataMind AI

Assistant Autonome d'Ingénierie de Données — agents AG2 + Azure OpenAI + Next.js
Projet de stage SMARTOVATE LTD — Juin–Juillet 2026

---

## Présentation

DataMind AI analyse automatiquement un jeu de données (CSV, JSON ou XLSX) à partir d'un objectif en langage naturel. Quatre agents collaborent :

- **Planner** : établit un plan d'analyse à partir de l'objectif et du fichier.
- **Executor** : écrit le code Python correspondant.
- **Critic** : vérifie les résultats de l'exécution et demande des corrections si besoin.
- **Reporter** : rédige le rapport final (synthèse, métriques, graphiques, risques).

Le code généré est exécuté dans un conteneur Docker isolé (sandbox). Le rapport final est produit en PDF (WeasyPrint) ou, à défaut, en HTML, et suivi en temps réel dans l'interface web.

---

## Stack technique

| Couche | Technologies |
|---|---|
| Agents IA | AG2 (`ag2`, API compatible AutoGen 0.2) + Azure OpenAI |
| Backend | FastAPI, Celery, Redis |
| Base de données | PostgreSQL 16 + pgvector |
| Rapports | WeasyPrint (PDF), repli HTML automatique |
| Stockage | Stockage local par défaut, Azure Blob Storage (optionnel) |
| Frontend | Next.js 16 + React 19 |
| Exécution sécurisée | Docker sandbox (`datamind-sandbox`) |

---

## Prérequis

- Python 3.11 (version cible du projet)
- Docker Desktop (pour le sandbox d'exécution)
- PostgreSQL 16 avec l'extension pgvector
- Redis
- Node.js 20 ou plus récent (frontend)
- Compte Azure avec accès Azure OpenAI (pour les analyses réelles, non requis pour les tests)

---

## Installation

### 1. Cloner le dépôt

```bash
git clone https://github.com/ton-username/datamind-ai.git
cd datamind-ai
```

### 2. Installer les dépendances Python

```bash
pip install -r requirements.txt
```

### 3. Construire l'image du sandbox

```bash
docker build -f sandbox/Dockerfile.sandbox -t datamind-sandbox sandbox
```

### 4. Configurer les variables d'environnement

```bash
cp .env.example .env
```

Renseigne au minimum les clés Azure OpenAI (`AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`). Toutes les variables sont décrites dans `.env.example`.

### 5. Installer le frontend

```bash
cd frontend
npm ci
cp .env.local.example .env.local
cd ..
```

---

## Lancement

### 1. Démarrer Redis et PostgreSQL

```bash
docker run -d --name datamind-redis -p 6379:6379 redis:7

docker run -d --name datamind-pg -p 5432:5432 \
  -e POSTGRES_PASSWORD=datamind -e POSTGRES_DB=datamind \
  pgvector/pgvector:pg16
```

### 2. Lancer l'API

```bash
uvicorn api.main:app --reload --port 8000
```

Les tables sont créées et migrées automatiquement au démarrage. Un échec de migration est journalisé sans empêcher l'API de démarrer.

### 3. Lancer le worker Celery

```bash
celery -A celery_app.celery_app worker --loglevel=info
```

Sous Windows, ajoute `--pool=solo` :

```bash
celery -A celery_app.celery_app worker --loglevel=info --pool=solo
```

### 4. Lancer le frontend

```bash
cd frontend
npm run dev
```

L'interface est disponible sur http://localhost:3000 et l'API sur http://localhost:8000.

---

## Architecture

```
 Fichier + objectif
        │
        ▼
  Fichier + objectif
        │
        ▼
  ┌──────────┐      ┌──────────┐      ┌─────────────────────────────────┐
  │ FastAPI  │ ───▶ │  Celery  │ ───▶ │ Planner                         │
  └──────────┘      └──────────┘      │    │                            │
                                     │    ▼                            │
                                     │ Executor ◀──▶ Critic            │
                                     │    │   (code exécuté dans       │
                                     │    │    le sandbox Docker)      │
                                     │    ▼                            │
                                     │ Reporter                        │
                                     └────────────────┬────────────────┘
                                                      │
                                                      ▼
                                     Rapport PDF (WeasyPrint)
                                     ou HTML de repli
                                                      │
                                                      ▼
                                                  Storage
                                       (local ou Azure Blob)

 Événements : Celery/agents ──▶ Redis (pub/sub + historique) ──▶ WebSocket /stream/{job_id} ──▶ Frontend
 Persistance : PostgreSQL (tables runs, agent_logs, plan_embeddings)
```

---

## Stockage

- **Local (par défaut)** : les fichiers sont écrits dans `storage_data/{job_id}/…` (entrée, graphiques, `report.pdf`, `report.html`, `report.json`). Le PDF est servi par `GET /reports/{job_id}/pdf`.
- **Azure Blob Storage** : activé avec `STORAGE_BACKEND=azure` et `AZURE_STORAGE_CONNECTION_STRING`. Les fichiers sont transmis via des URLs SAS d'une durée de `AZURE_STORAGE_SAS_EXPIRY_MINUTES` minutes ; l'API répond alors par une redirection 307 vers l'URL SAS.

---

## Endpoints API

| Méthode | Route | Rôle |
|---|---|---|
| POST | `/analyse/` | Lance une analyse (multipart : `objective`, `file` en `.csv`, `.json` ou `.xlsx`) ; renvoie `job_id` |
| GET | `/result/{job_id}` | État et résultat de l'analyse (Celery, avec repli sur la base) |
| GET | `/events/{job_id}` | Historique des événements d'une analyse (Redis) |
| WS | `/stream/{job_id}` | Flux d'événements en temps réel |
| GET | `/runs` | Liste paginée des analyses (`limit`, `offset`, `status`) |
| GET | `/stats` | Statistiques agrégées (succès, durée moyenne, coût moyen) |
| GET | `/runs/{job_id}/logs` | Journal des agents, tokens et coût par étape |
| GET | `/reports/{job_id}` | Métadonnées du rapport (rapport JSON, URLs, graphiques, avertissements) |
| GET | `/reports/{job_id}/pdf` | Rapport PDF (`?download=1` pour le télécharger) |
| GET | `/reports/{job_id}/html` | Rapport HTML (repli si le PDF n'est pas disponible) |
| GET | `/reports/{job_id}/charts/{name}` | Graphique généré par l'analyse |

---

## Les 6 modes de défaillance et leur traitement

| Défaillance | Traitement |
|---|---|
| **Boucle infinie des agents** | `LoopGuard` détecte un code identique déjà produit dans la fenêtre récente, ou une erreur / critique répétée à l'identique ; l'analyse s'arrête avec le code `AGENT_LOOP` et un avertissement `SYSTEM` est publié. |
| **Timeout ou dépassement mémoire du sandbox** | Le conteneur est tué (`docker kill`) puis supprimé (`docker rm -f`). Limites : `SANDBOX_TIMEOUT_SECONDS` (30 s par défaut) et `SANDBOX_MEMORY_LIMIT` (512m par défaut). Codes `SANDBOX_TIMEOUT` / `SANDBOX_OOM`. |
| **Dépassement de la fenêtre de contexte** | Le contexte envoyé aux agents est tronqué selon un budget de tokens calculé avec tiktoken (`CONTEXT_TOKEN_LIMIT`, 100 000 par défaut). |
| **Bibliothèques hallucinées** | Une vingtaine de bibliothèques sont préinstallées dans le sandbox. Les imports absents sont détectés avant exécution (`MISSING_MODULE`, sans lancer Docker). `SANDBOX_ALLOW_PIP=true` autorise `pip install` pendant l'exécution (réseau activé). |
| **Déconnexions WebSocket** | L'historique des événements est conservé dans Redis pendant 1 h (TTL 3600 s), chaque événement porte un numéro de séquence (`seq`) pour éviter les doublons, et le frontend se reconnecte avec un backoff exponentiel. |
| **Collisions de stockage** | Chaque clé est préfixée par le `job_id`, et les écritures sont atomiques (fichier temporaire `.tmp` puis remplacement). |

---

## Suivi des tokens et du coût

Les tokens sont comptés par étape et stockés dans `agent_logs`, puis agrégés dans `runs`. Lorsque la bibliothèque AG2 ne fournit pas les compteurs, ils sont estimés avec tiktoken (`tokens_source = estimated`). Le coût est calculé à partir des tarifs `LLM_PRICE_INPUT_PER_1M` (2,50 USD par défaut) et `LLM_PRICE_OUTPUT_PER_1M` (10,00 USD par défaut). Si ces variables sont vides, le coût n'est pas suivi et l'interface l'indique.

---

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

Les tests n'ont besoin d'aucune clé Azure, ni de PostgreSQL ou Redis en fonctionnement. Les vérifications manuelles (connexion Azure, base de données, embeddings, timeout du sandbox, POC à deux agents) se trouvent dans `scripts/` et s'exécutent à la demande, par exemple `python scripts/check_azure_connection.py`.

---

## WeasyPrint sous Windows

WeasyPrint a besoin des bibliothèques GTK3 / Pango. Sous Windows, installe-les avec MSYS2 :

```bash
pacman -S mingw-w64-x86_64-pango
```

Puis ajoute `C:\msys64\mingw64\bin` au `PATH`, ou définis la variable `WEASYPRINT_DLL_DIRECTORIES`. Si ces bibliothèques sont absentes, l'application ne plante pas : elle produit automatiquement un rapport HTML à la place du PDF, avec un avertissement.

---

## Arborescence du projet

```
datamind-ai/
├── agents/                   # Agents AG2 et pipeline d'orchestration
│   ├── pipeline.py           # Orchestration Planner → Executor ↔ Critic → Reporter
│   ├── planner.py
│   ├── executor.py
│   ├── critic.py
│   ├── reporter.py
│   ├── loop_guard.py         # Détection des boucles
│   ├── usage.py              # Suivi des tokens et du coût
│   └── errors.py             # PipelineError et codes d'erreur
├── api/
│   ├── __init__.py
│   └── main.py               # Routes FastAPI et WebSocket
├── reports/
│   ├── schema.py             # Schéma du rapport
│   ├── pdf_report.py         # Rendu HTML puis PDF (WeasyPrint)
│   ├── builder.py            # Construction et stockage du rapport
│   └── templates/
│       └── report.html.j2
├── sandbox/
│   ├── Dockerfile.sandbox
│   ├── requirements-sandbox.txt
│   ├── libraries.py          # Bibliothèques disponibles dans le sandbox
│   └── run_in_sandbox.py     # Exécution du code dans Docker
├── storage/
│   ├── base.py
│   ├── local.py
│   └── azure_blob.py
├── frontend/                 # Next.js 16 + React 19
│   ├── app/                  # Pages : dashboard, new, run, history
│   ├── components/
│   ├── lib/                  # Client API, formats, flux WebSocket
│   └── package.json
├── scripts/                  # Vérifications manuelles
├── tests/                    # Tests pytest
├── celery_app.py             # Configuration Celery
├── tasks.py                  # Tâche Celery run_analysis_task
├── db.py                     # PostgreSQL : migrations, runs, logs
├── events.py                 # Événements Redis (historique + pub/sub)
├── embeddings.py             # Embeddings Azure OpenAI
├── context_manager.py        # Budget de tokens
├── pytest.ini
├── requirements.txt
├── requirements-dev.txt
├── .env.example              # Template sans valeurs réelles
├── OAI_CONFIG_LIST.example
└── README.md
```

---

## Avancement

- [x] Phases 1 à 4 terminées (agents, sandbox, API FastAPI + Celery + Redis, rapports, frontend Next.js, tests)
- [ ] Vérification de bout en bout avec de vraies clés Azure
- [ ] Rapport de stage
- [ ] Vidéo de démonstration

---

## Auteur

Abdelkhalek Bakkari — CEO & Founder, SMARTOVATE LTD
