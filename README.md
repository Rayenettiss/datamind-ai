# DataMind AI

Assistant autonome d'ingénierie de données : à partir d'un fichier CSV, JSON ou XLSX et d'un objectif en langage naturel, quatre agents IA (AG2 + Azure OpenAI) planifient l'analyse, écrivent et corrigent le code Python exécuté dans un sandbox Docker, puis produisent un rapport PDF suivi en direct dans une interface Next.js.

## Table des matières

- [Présentation](#présentation)
- [Fonctionnalités](#fonctionnalités)
- [Captures et flux utilisateur](#captures-et-flux-utilisateur)
- [Architecture](#architecture)
- [Stack technique](#stack-technique)
- [Prérequis](#prérequis)
- [Installation pas à pas](#installation-pas-à-pas)
- [Lancement](#lancement)
- [Premier test](#premier-test)
- [Configuration](#configuration)
- [API](#api)
- [Fiabilité et modes de défaillance](#fiabilité-et-modes-de-défaillance)
- [Tests](#tests)
- [Arborescence du projet](#arborescence-du-projet)
- [Dépannage](#dépannage)
- [Avancement et limites connues](#avancement-et-limites-connues)
- [Documentation détaillée](#documentation-détaillée)
- [Auteur et encadrement](#auteur-et-encadrement)
- [Licence](#licence)

## Présentation

**Le problème.** Analyser un jeu de données demande d'écrire du code, de le déboguer, de produire des graphiques puis de rédiger un compte rendu. DataMind AI automatise cette chaîne : l'utilisateur dépose un fichier, décrit ce qu'il veut savoir, et obtient un rapport.

**Ce que fait le système.** Quatre agents collaborent, orchestrés par un pipeline Python :

- **Planner** : décompose l'objectif en étapes numérotées. Il n'écrit jamais de code.
- **Executor** : écrit le script Python, seul agent à produire du code. Ce script est exécuté dans un conteneur Docker isolé.
- **Critic** : si le script échoue, analyse l'erreur (type et ligne) et donne des instructions de correction en langage naturel. Il n'écrit jamais de code.
- **Reporter** : produit le rapport sous forme de JSON structuré (synthèse, métriques, tableaux, graphiques, facteurs de risque, conclusions, limites), rendu en PDF.

**Les trois cas d'usage ciblés.**

1. **Analyse de données** : statistiques, agrégations, corrélations, valeurs aberrantes et graphiques calculés avec pandas et matplotlib sur le fichier fourni.
2. **Auto-débogage** : quand le script généré échoue, le cycle Executor, sandbox, Critic, Executor se répète (5 tentatives au plus) jusqu'au succès. Une détection de boucle arrête les cycles stériles.
3. **Génération de rapport PDF** : page de garde, résumé exécutif, métriques, graphiques, facteurs de risque colorés (rouge, vert, orange), conclusions et annexe technique, avec repli HTML si le PDF est impossible.

## Fonctionnalités

- Analyse de fichiers `.csv`, `.json` et `.xlsx` à partir d'un objectif libre.
- Exécution du code généré dans un conteneur Docker : mémoire, CPU et nombre de processus limités, **sans réseau** par défaut, timeout, liste fermée de 20 bibliothèques.
- Boucle d'auto-correction Executor/Critic avec détection de boucle (`AGENT_LOOP`).
- Suivi en direct des agents (WebSocket) avec reprise après déconnexion (historique Redis numéroté, reconnexion avec backoff).
- Rapport PDF (WeasyPrint) ou HTML de repli, graphiques inclus.
- Suivi des tokens, de la durée et d'un coût **estimé** par agent et par run.
- Mémoire long terme : les plans des analyses réussies sont indexés (pgvector) et les 3 plus proches (similarité supérieure à 0,75 par défaut) sont fournis au Planner.
- Stockage local par défaut, Azure Blob Storage en option (URL SAS).
- Historique, statistiques et aperçu de rapport dans l'interface ; erreurs typées (`DOCKER_UNAVAILABLE`, `SANDBOX_TIMEOUT`, etc.) visibles à l'écran.

## Captures et flux utilisateur

Pas d'images dans ce dépôt : voici les quatre écrans tels que le code les produit.

1. **Dashboard** (`/dashboard`) : quatre cartes (Total Runs, Avg. Cost, Success Rate, Avg. Duration) calculées par `GET /stats`, puis un tableau « Recent Runs » (objectif, statut, durée, tokens, coût, action). Les données manquantes sont affichées honnêtement (« Not tracked yet », « — »). Un état vide invite à lancer une première analyse.
2. **New Analysis** (`/new`) : zone de dépôt de fichier (CSV, JSON ou XLSX, 50 Mo au plus côté interface), champ « Objective », bouton « Run analysis ». À l'envoi, un toast « Analysis started » s'affiche et l'on bascule sur l'écran suivant.
3. **Live Run** (`/run/<job_id>`) : barre de progression en quatre étapes (Planning, Executing, Critiquing, Reporting), chronomètre, fil d'activité des agents (aperçu de chaque étape) et panneau de détail (plan, script Python, diagnostic du Critic, résumé). Le Critic apparaît « skipped » si le premier script réussit. Une bannière indique les reconnexions (« Reconnecting in Ns… »). À la fin, toast « Analysis complete » puis redirection vers l'aperçu du rapport ; en cas d'échec, un encadré rouge affiche le code d'erreur et le message.
4. **Report Preview** (`/history/<job_id>`) : fil d'Ariane, bouton « Download PDF », aperçu du PDF dans la page (ou du HTML de repli avec une note), tableau « Risk Factors » (Risk, Favorable, Watch) et panneau « Analysis Details » (fichier source, objectif, durée, tokens, coût, agents mobilisés). La page `/history` liste toutes les analyses, avec filtres et pagination.

## Architecture

```mermaid
flowchart LR
    U["Utilisateur"] --> FE["Frontend Next.js"]
    FE -->|"POST /analyse/ : fichier + objectif"| API["API FastAPI"]
    API -->|"apply_async, task_id = job_id"| RD[("Redis")]
    RD --> W["Worker Celery"]
    W --> PIPE["Pipeline"]
    subgraph AG["Agents AG2 + Azure OpenAI"]
        PL["Planner"] --> EX["Executor"]
        EX <-->|"échec : diagnostic puis correction"| CR["Critic"]
        EX --> RP["Reporter"]
    end
    PIPE --> AG
    EX -->|"code Python"| SB["Sandbox Docker"]
    RP --> REP["Rapport HTML + PDF"]
    REP --> ST[("Storage local ou Azure Blob")]
    PIPE --> PG[("PostgreSQL + pgvector")]
    PIPE -->|"événements numérotés"| RD
    RD -->|"pub/sub"| API
    API -->|"WebSocket /stream/job_id"| FE
    API -->|"PDF, rapport, historique"| FE
```

Le frontend envoie le fichier à l'API, qui met une tâche Celery en file (Redis). Le worker exécute le pipeline : Planner, Executor (code exécuté dans Docker), boucle Executor/Critic en cas d'échec, puis Reporter. Chaque étape publie un événement numéroté sur Redis, relayé en WebSocket vers l'interface ; PostgreSQL garde la trace permanente (runs, journal des agents, plans mémorisés) et le storage conserve le rapport. Détails, diagramme de séquence complet, mémoire à trois niveaux et protocole d'événements : [docs/architecture.md](docs/architecture.md).

## Stack technique

| Couche | Technologies |
|---|---|
| Agents IA | AG2 (paquet `ag2`, `import autogen`, API de type AutoGen 0.2) + Azure OpenAI |
| Backend | FastAPI, Celery, Redis |
| Base de données | PostgreSQL 16 + pgvector |
| Rapports | Jinja2, WeasyPrint (PDF), repli HTML |
| Stockage | Local (par défaut), Azure Blob Storage (optionnel) |
| Frontend | Next.js 16, React 19, Tailwind CSS 4, TypeScript |
| Exécution sécurisée | Docker (image `datamind-sandbox`, Python 3.11) |
| Tests | pytest |

## Prérequis

- Python 3.11 (version cible ; la suite de tests a été exécutée avec Python 3.13 pour cette documentation).
- Docker Desktop (Windows, macOS) ou Docker Engine (Linux), démarré.
- Node.js 20.9 ou plus récent (exigence de Next.js 16).
- Redis et PostgreSQL 16 avec pgvector : les commandes ci-dessous les lancent dans Docker.
- Pour de vraies analyses : un accès Azure OpenAI (modèle de chat et, pour la mémoire long terme, un modèle d'embeddings 1536 dimensions). Non requis pour les tests.
- Pour le PDF sous Windows : les bibliothèques GTK3/Pango (voir [docs/rapport-pdf.md](docs/rapport-pdf.md#installer-weasyprint-sous-windows)). Sans elles, un rapport HTML est produit à la place.

## Installation pas à pas

Les commandes Windows (PowerShell) sont données en premier, puis macOS/Linux.

### 1. Récupérer le code

```powershell
# Windows (PowerShell)
git clone https://github.com/Rayenettiss/datamind-ai.git C:\datamind-ai
cd C:\datamind-ai
```

```bash
# macOS / Linux
git clone https://github.com/Rayenettiss/datamind-ai.git
cd datamind-ai
```

Tant que la Pull Request de la phase 4 n'est pas fusionnée, le code complet se trouve sur la branche `phase-4-completion` : `git checkout phase-4-completion`.

### 2. Environnement Python

```powershell
# Windows (PowerShell)
py -3.11 -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Si PowerShell refuse d'exécuter le script d'activation : `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`, puis relancer l'activation.

```bash
# macOS / Linux
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Pour les tests, installer plutôt `requirements-dev.txt` (qui inclut `requirements.txt` et pytest).

### 3. Image du sandbox

Docker démarré :

```bash
docker build -f sandbox/Dockerfile.sandbox -t datamind-sandbox sandbox
```

La commande est identique sous PowerShell et bash. À refaire si `sandbox/requirements-sandbox.txt` change.

### 4. Variables d'environnement

```powershell
# Windows (PowerShell)
Copy-Item .env.example .env
```

```bash
# macOS / Linux
cp .env.example .env
```

Renseigner au minimum `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT` et `AZURE_OPENAI_DEPLOYMENT` (et les variables `AZURE_OPENAI_EMBEDDING_*` pour la mémoire long terme). Détail de chaque variable, y compris un piège sur les variables lues avant le chargement de `.env` : [docs/configuration.md](docs/configuration.md). Vérifier la connexion au modèle :

```bash
python scripts/check_azure_connection.py
```

### 5. Frontend

```powershell
# Windows (PowerShell)
cd frontend
npm ci
Copy-Item .env.local.example .env.local
cd ..
```

```bash
# macOS / Linux
cd frontend && npm ci && cp .env.local.example .env.local && cd ..
```

`frontend/.env.local` contient `NEXT_PUBLIC_API_URL=http://localhost:8000`.

## Lancement

Quatre terminaux, tous ouverts à la racine du dépôt (sauf le frontend), environnement virtuel activé dans les terminaux Python. **L'API et le worker doivent être lancés depuis la même racine** : ils partagent les dossiers relatifs `uploads/` et `storage_data/`.

### Terminal 1 : Redis et PostgreSQL

Premier démarrage :

```powershell
# Windows (PowerShell)
docker run -d --name datamind-redis -p 6379:6379 redis:7-alpine
docker run -d --name datamind-postgres -p 5432:5432 `
  -e POSTGRES_PASSWORD=datamind -e POSTGRES_DB=datamind pgvector/pgvector:pg16
```

```bash
# macOS / Linux
docker run -d --name datamind-redis -p 6379:6379 redis:7-alpine
docker run -d --name datamind-postgres -p 5432:5432 \
  -e POSTGRES_PASSWORD=datamind -e POSTGRES_DB=datamind pgvector/pgvector:pg16
```

Démarrages suivants : `docker start datamind-redis datamind-postgres`. Les identifiants correspondent à `DATABASE_URL` de `.env.example`. Les tables sont créées et migrées automatiquement au démarrage de l'API.

### Terminal 2 : API

```bash
uvicorn api.main:app --reload --port 8000
```

Documentation interactive : http://localhost:8000/docs.

### Terminal 3 : worker Celery

```powershell
# Windows (PowerShell) : --pool=solo est obligatoire
celery -A celery_app.celery_app worker --loglevel=info --pool=solo
```

```bash
# macOS / Linux
celery -A celery_app.celery_app worker --loglevel=info
```

C'est ce processus qui exécute le pipeline et génère le PDF : les variables `SANDBOX_*` et `WEASYPRINT_DLL_DIRECTORIES` doivent être définies dans **son** terminal (voir [docs/configuration.md](docs/configuration.md)).

### Terminal 4 : frontend

```bash
cd frontend
npm run dev
```

Interface : http://localhost:3000 (ouvrir `/dashboard` ou `/new`).

## Premier test

Créer un petit fichier de ventes (contient une valeur manquante et un prix aberrant) :

```powershell
# Windows (PowerShell)
@'
date,produit,quantite,prix_unitaire
2026-01-03,Clavier,12,25.50
2026-01-05,Souris,30,12.90
2026-01-08,Ecran,5,189.00
2026-01-12,Clavier,8,25.50
2026-01-15,Souris,,12.90
2026-01-18,Ecran,7,189.00
2026-01-22,Casque,15,59.90
2026-01-25,Clavier,10,25.50
2026-01-28,Souris,22,129.00
2026-02-02,Casque,9,59.90
2026-02-05,Ecran,6,189.00
2026-02-09,Clavier,14,25.50
'@ | Set-Content -Encoding ascii ventes.csv
```

```bash
# macOS / Linux
cat > ventes.csv <<'EOF'
date,produit,quantite,prix_unitaire
2026-01-03,Clavier,12,25.50
2026-01-05,Souris,30,12.90
2026-01-08,Ecran,5,189.00
2026-01-12,Clavier,8,25.50
2026-01-15,Souris,,12.90
2026-01-18,Ecran,7,189.00
2026-01-22,Casque,15,59.90
2026-01-25,Clavier,10,25.50
2026-01-28,Souris,22,129.00
2026-02-02,Casque,9,59.90
2026-02-05,Ecran,6,189.00
2026-02-09,Clavier,14,25.50
EOF
```

Dans l'interface, ouvrir http://localhost:3000/new, déposer `ventes.csv` et saisir l'objectif :

> Analyse les ventes par produit : chiffre d'affaires, quantités vendues, et signale les anomalies (valeurs manquantes, prix aberrants). Produis au moins un graphique.

Ce qu'on doit observer (comportement attendu d'après le code ; un run complet avec de vraies clés Azure reste à valider, voir [Avancement](#avancement-et-limites-connues)) :

| Écran | Attendu |
|---|---|
| New Analysis | Le fichier apparaît avec sa taille, le bouton s'active, toast « Analysis started », redirection vers `/run/<job_id>` |
| Live Run | Planner « running » puis « done » (le plan s'affiche dans le panneau de détail), Executor « running » puis « done » (script Python), Critic « skipped » si le script passe du premier coup (sinon « running » puis « done », avec le diagnostic), Reporter « done » ; toast « Analysis complete » puis redirection après 1,5 s |
| Report Preview | PDF dans l'iframe, tableau Risk Factors (la valeur manquante et le prix aberrant sont des candidats), « Download PDF » actif ; à droite durée, tokens et coût marqué « estimated » ; les agents mobilisés avec leur durée |
| Dashboard | Total Runs à 1, taux de réussite, durée et coût moyens renseignés ; l'analyse apparaît dans « Recent Runs » |

Sans clés Azure, le run se termine en `FAILED` avec le code `LLM_ERROR` (par exemple « Connection error. ») : c'est le comportement vérifié pour cette documentation. Vérification rapide en ligne de commande :

```powershell
Invoke-RestMethod http://localhost:8000/stats
```

```bash
curl -s http://localhost:8000/stats
```

## Configuration

Toute la configuration passe par `.env` (modèle : `.env.example`) et `frontend/.env.local`. Variables principales :

| Variable | Défaut | Rôle |
|---|---|---|
| `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT` | aucun (requises) | Modèle de chat des agents |
| `AZURE_OPENAI_EMBEDDING_ENDPOINT`, `_API_KEY`, `_DEPLOYMENT`, `_API_VERSION` | `text-embedding-3-small`, `2023-05-15` | Embeddings de la mémoire long terme (non bloquants) |
| `PLAN_SIMILARITY_THRESHOLD` | `0.75` | Seuil de réutilisation d'un plan passé |
| `DATABASE_URL` | `postgresql://postgres:datamind@localhost:5432/datamind` | PostgreSQL |
| `REDIS_URL` | `redis://localhost:6379/0` | Broker Celery, résultats, événements |
| `STORAGE_BACKEND`, `LOCAL_STORAGE_DIR` | `local`, `storage_data` | Stockage des fichiers et rapports |
| `AZURE_STORAGE_CONNECTION_STRING`, `AZURE_STORAGE_CONTAINER` | aucun, `datamind` | Seulement avec `STORAGE_BACKEND=azure` |
| `LLM_PRICE_INPUT_PER_1M`, `LLM_PRICE_OUTPUT_PER_1M` | `2.50`, `10.00` | Prix pour estimer le coût (vide : coût non suivi) |
| `SANDBOX_TIMEOUT_SECONDS`, `SANDBOX_MEMORY_LIMIT`, `SANDBOX_ALLOW_PIP` | `30`, `512m`, faux | Limites du sandbox |
| `CONTEXT_TOKEN_LIMIT` | `100000` | Budget de tokens avant troncature d'un prompt |
| `FRONTEND_ORIGINS` | `http://localhost:3000` | Origines autorisées par CORS |
| `NEXT_PUBLIC_API_URL` (frontend) | `http://localhost:8000` | URL de l'API |

Liste complète, valeurs par défaut, fichiers de lecture et pièges : [docs/configuration.md](docs/configuration.md).

## API

| Méthode | Route | Rôle |
|---|---|---|
| POST | `/analyse/` | Lance une analyse (multipart : `objective`, `file` en `.csv`, `.json` ou `.xlsx`) ; renvoie `{"job_id"}` |
| GET | `/result/{job_id}` | Statut (`PENDING`, `RUNNING`, `DONE`, `FAILED`) et résultat |
| GET | `/events/{job_id}` | Historique des événements d'un run (Redis, 1 h) |
| WS | `/stream/{job_id}` | Événements en direct |
| GET | `/runs` | Liste paginée (`limit` 1 à 100, `offset`, `status`) |
| GET | `/stats` | Statistiques agrégées |
| GET | `/runs/{job_id}/logs` | Run et journal des agents (tokens, coût, durée) |
| GET | `/reports/{job_id}` | Rapport structuré, URL du PDF et du HTML, graphiques, avertissements |
| GET | `/reports/{job_id}/pdf` | PDF (`?download=1` pour forcer le téléchargement) |
| GET | `/reports/{job_id}/html` | Rapport HTML de repli |
| GET | `/reports/{job_id}/charts/{name}` | Image d'un graphique |

Paramètres, validations, formes JSON exactes, codes de statut et exemples `curl` / PowerShell : [docs/api.md](docs/api.md).

## Fiabilité et modes de défaillance

Le cahier des charges (CDC) liste six défaillances à anticiper. Chacune a un mécanisme, un code d'erreur quand c'est pertinent et des tests.

| # | Défaillance | Mécanisme | Code |
|---|---|---|---|
| 1 | Boucle infinie des agents | `LoopGuard` : même code, même erreur ou même diagnostic répétés | `AGENT_LOOP` |
| 2 | Timeout ou dépassement mémoire du sandbox | `docker kill` puis `docker rm -f`, limites mémoire/CPU/PIDs | `SANDBOX_TIMEOUT`, `SANDBOX_OOM` |
| 3 | Dépassement de la fenêtre de contexte | Budget de tokens (tiktoken) et troncature avec avertissement | avertissement |
| 4 | Bibliothèques hallucinées | 20 bibliothèques préinstallées, imports vérifiés avant exécution, `pip` optionnel | `MISSING_MODULE` (interne) |
| 5 | Déconnexions WebSocket | Historique Redis (1 h) avec numéros `seq`, reconnexion avec backoff | aucun |
| 6 | Collisions de stockage | Clés préfixées par `job_id`, écritures atomiques | aucun |

Mécanismes, reproduction manuelle et tests de chaque cas : [docs/failure-modes.md](docs/failure-modes.md). Table complète des codes d'erreur : [docs/agents.md](docs/agents.md#codes-derreur).

## Tests

```powershell
# Windows (PowerShell), environnement virtuel activé
pip install -r requirements-dev.txt
pytest
cd frontend; npm run lint; cd ..
```

```bash
# macOS / Linux
pip install -r requirements-dev.txt
pytest
(cd frontend && npm run lint)
```

La suite pytest (71 tests passés et 1 ignoré lors de la dernière exécution, sous Python 3.13) n'a besoin ni de clés Azure, ni de PostgreSQL, Redis ou Docker. Détail des fichiers de test, scripts manuels de `scripts/` et checklist de bout en bout des trois cas d'usage : [docs/testing.md](docs/testing.md).

## Arborescence du projet

```text
datamind-ai/
├── agents/
│   ├── pipeline.py            # Orchestration Planner > Executor <> Critic > Reporter
│   ├── planner.py             # Agent Planner (plan, jamais de code)
│   ├── executor.py            # Agent Executor (seul à écrire du Python)
│   ├── critic.py              # Agent Critic (diagnostic en langage naturel)
│   ├── reporter.py            # Agent Reporter (rapport JSON)
│   ├── loop_guard.py          # Détection des boucles
│   ├── usage.py               # Suivi des tokens et du coût
│   └── errors.py              # PipelineError et codes d'erreur
├── api/
│   └── main.py                # Routes FastAPI et WebSocket
├── reports/
│   ├── schema.py              # Schéma ReporterReport et analyse tolérante
│   ├── pdf_report.py          # Rendu HTML (Jinja2) et PDF (WeasyPrint)
│   ├── builder.py             # Construction et stockage du rapport
│   └── templates/report.html.j2   # Gabarit du rapport
├── sandbox/
│   ├── Dockerfile.sandbox     # Image datamind-sandbox (python:3.11-slim)
│   ├── requirements-sandbox.txt   # Les 20 bibliothèques de l'image
│   ├── libraries.py           # Liste autorisée et détection des imports manquants
│   └── run_in_sandbox.py      # Exécution du code dans Docker
├── storage/
│   ├── __init__.py            # get_storage() : local ou Azure
│   ├── base.py                # Interface Storage et validation des clés
│   ├── local.py               # Stockage local (écriture atomique)
│   └── azure_blob.py          # Azure Blob Storage (URL SAS)
├── frontend/                  # Application Next.js 16 / React 19
│   ├── app/                   # Pages (dashboard, new, run/[job_id], history, history/[job_id])
│   ├── components/            # Sidebar, Topbar, StatusBadge, Toast, States, RunsTable, RiskFactorsTable
│   ├── lib/                   # api, types, format, useJobStream, jobReducer
│   ├── .env.local.example     # NEXT_PUBLIC_API_URL
│   └── package.json
├── tests/                     # Suite pytest (agents, sandbox, API, rapports, stockage)
├── scripts/                   # Vérifications manuelles (Azure, base, embeddings, timeout, POC)
├── docs/                      # Documentation détaillée
├── celery_app.py              # Configuration Celery
├── tasks.py                   # Tâche run_analysis_task
├── db.py                      # PostgreSQL : migrations, runs, logs, mémoire vectorielle
├── events.py                  # Événements Redis (pub/sub, historique, seq)
├── embeddings.py              # Embeddings Azure OpenAI (client paresseux)
├── context_manager.py         # Budget de tokens et troncature
├── pytest.ini                 # Collecte limitée à tests/
├── requirements.txt           # Dépendances
├── requirements-dev.txt       # Dépendances + pytest
├── .env.example               # Modèle de configuration
├── OAI_CONFIG_LIST.example    # Ancien modèle de configuration AG2, non utilisé par le code
└── README.md
```

Créés à l'exécution et ignorés par git : `uploads/` (fichiers envoyés), `storage_data/` (rapports et graphiques), `venv/`, `frontend/node_modules/`.

## Dépannage

| Symptôme | Cause probable | Solution |
|---|---|---|
| Pas de PDF, avertissement « PDF indisponible (WeasyPrint/GTK manquant) », rapport HTML affiché | Windows : bibliothèques GTK3/Pango absentes pour le worker | Installer Pango avec MSYS2 (`pacman -S mingw-w64-x86_64-pango`) et définir `WEASYPRINT_DLL_DIRECTORIES` (par exemple `C:\msys64\mingw64\bin`) dans le terminal du worker ; vérifier avec `python -m weasyprint --info`. Voir [docs/rapport-pdf.md](docs/rapport-pdf.md#installer-weasyprint-sous-windows) |
| Erreur `DOCKER_UNAVAILABLE` (« Docker est introuvable… ») ou boucle Executor/Critic dont l'erreur mentionne « error during connect » ou « failed to connect to the docker API » | Docker Desktop n'est pas démarré, ou la CLI `docker` n'est pas dans le `PATH` | Démarrer Docker Desktop, attendre qu'il soit prêt, tester `docker ps`, relancer. Selon la version de la CLI, un démon arrêté n'est pas toujours reconnu comme `DOCKER_UNAVAILABLE` (voir [limites](#avancement-et-limites-connues)) |
| Erreur `SANDBOX_IMAGE_MISSING` (« Unable to find image ») | L'image du sandbox n'est pas construite | `docker build -f sandbox/Dockerfile.sandbox -t datamind-sandbox sandbox` |
| Message `[db] pgvector indisponible, mémoire long terme désactivée` dans le journal de l'API ; avertissements « pgvector similarity search failed » dans les logs des runs | L'instance PostgreSQL n'a pas l'extension `vector` (image `postgres` simple) | Utiliser l'image `pgvector/pgvector:pg16` (recréer le conteneur). Les analyses fonctionnent sans, mais sans mémoire long terme |
| Le worker plante ou ne traite rien sous Windows (erreurs de type `ValueError: not enough values to unpack`) | Le pool par défaut (`prefork`) n'est pas supporté sous Windows | Lancer `celery -A celery_app.celery_app worker --loglevel=info --pool=solo` (un seul job à la fois) |
| `Address already in use` ou port occupé (8000, 3000, 6379, 5432) | Un autre processus utilise le port | Windows : `Get-NetTCPConnection -LocalPort 8000` puis `Stop-Process -Id <PID>` ; Linux/macOS : `lsof -i :8000`. Ou changer de port (`--port`, `npm run dev -- -p 3001`) en adaptant `NEXT_PUBLIC_API_URL` et `FRONTEND_ORIGINS`. Pour Redis/PostgreSQL : une instance locale peut déjà écouter le port |
| Console du navigateur : « blocked by CORS policy » ; l'interface affiche « Couldn't reach the backend » | L'origine du frontend n'est pas dans `FRONTEND_ORIGINS` (par exemple Next.js a pris le port 3001) | `FRONTEND_ORIGINS=http://localhost:3000,http://localhost:3001` dans `.env`, puis redémarrer l'API |
| Avertissement « tiktoken indisponible … estimation len(text)//4 » dans les logs | tiktoken télécharge son encodage `o200k_base` au premier usage ; hors ligne ou derrière un proxy, le téléchargement échoue | Aucune action bloquante : le repli estime les tokens (moins précis). Pour une mesure exacte, autoriser l'accès réseau au premier lancement (tiktoken peut aussi réutiliser un cache local, voir sa variable `TIKTOKEN_CACHE_DIR`) |
| Le PDF est « introuvable » (404) alors que le run est `DONE` | L'API et le worker ont été lancés depuis des dossiers différents : `storage_data/` relatif | Lancer les deux depuis la racine du dépôt, ou définir `LOCAL_STORAGE_DIR` en chemin absolu |
| Une valeur de `SANDBOX_TIMEOUT_SECONDS`, `SANDBOX_MEMORY_LIMIT` ou `REDIS_URL` placée dans `.env` semble ignorée | Ces variables sont lues avant le chargement de `.env` | La définir dans l'environnement du shell (`$env:SANDBOX_TIMEOUT_SECONDS = "60"`), voir [docs/configuration.md](docs/configuration.md#piège-connu--variables-placées-uniquement-dans-env) |
| Le WebSocket ne se connecte pas (404 sur `/stream/...`) | Le paquet `websockets` manque dans l'environnement de l'API | `pip install -r requirements.txt` |
| `npm run build` échoue hors ligne | Les polices Google sont téléchargées pendant la compilation | Lancer le build avec un accès réseau |

## Avancement et limites connues

**Vérifié** (environnement cloud sans clés Azure ni démon Docker, pour rédiger cette documentation) :

- La suite pytest passe (71 tests, 1 ignoré) ; `npm run lint` et `npx tsc --noEmit` sont sans erreur.
- Avec une vraie API (uvicorn), Redis et PostgreSQL : migrations, formes de `/stats`, `/runs`, `/result`, `/events`, `/reports/*`, `/runs/{id}/logs`, WebSocket avec événements numérotés, TTL de l'historique, chemin d'échec `LLM_ERROR`.
- Un run complet avec agents simulés produit un PDF valide, rangé dans le storage et servi par l'API (rendu PDF vérifié sous Linux).

**À valider avec de vraies clés et sur la machine de développement Windows** :

- Un run de bout en bout avec Azure OpenAI : format d'endpoint attendu (le code utilise `api_type: "openai"` avec `base_url`), compteurs de tokens réels d'AG2 (sinon estimation tiktoken), qualité des plans, du code et des rapports.
- Le sandbox avec un vrai Docker : timeout, OOM, image absente, montage de volume sous Windows. Ces cas ne sont couverts que par des tests simulés.
- La mémoire long terme avec pgvector (aucune instance pgvector n'était disponible pour la vérification).
- WeasyPrint sous Windows (installation GTK via MSYS2), Azure Blob Storage et la reconnexion WebSocket en conditions réelles.
- Les objectifs de performance du CDC (moins de 3 minutes pour moins de 50 000 lignes ; rapport en moins de 30 s).
- **Cas d'usage 2 (auto-débogage) : validé sur 2 types d'erreur sur 6** (`SyntaxError`, `NameError`, `KeyError`, `ModuleNotFoundError`, `IndexError`, `ZeroDivisionError`) ; les 4 autres restent à valider. Le système corrige le script qu'il a lui-même généré : il n'accepte pas de script fourni par l'utilisateur et ne produit pas de diff avant/après.

**Constats relevés en documentant le code (non corrigés)** :

- Un démon Docker arrêté n'est pas détecté comme `DOCKER_UNAVAILABLE` avec la CLI 29.9.3 observée (code retour 1 au lieu de 125) : le pipeline passe par le Critic au lieu de s'arrêter proprement.
- `SANDBOX_*` et `REDIS_URL` (Celery et publication d'événements) ne sont pas pris en compte depuis `.env` seul (ordre d'import).
- Ni le Planner ni l'Executor ne reçoivent les colonnes du fichier ; les erreurs de colonnes sont rattrapées par la boucle Critic.
- Après la 5e tentative échouée, un dernier appel Critic puis Executor est encore effectué et son code, jamais exécuté, est enregistré comme `code` du résultat.
- Le mot `TERMINATE` demandé au Planner reste dans le texte du plan.
- `AZURE_OPENAI_API_VERSION` figure dans `.env.example` mais n'est lue nulle part ; `OAI_CONFIG_LIST.example` et `gevent` (dans `requirements.txt`) ne sont pas utilisés par le code.
- Pas de fenêtre glissante de 10 messages ni de retry avec backoff sur Azure Blob (prévus par le CDC) ; pas d'authentification ni de limite de taille d'envoi côté API.
- `frontend/README.md` est le texte généré par `create-next-app`, pas une documentation du projet. Les limites de l'interface sont listées dans [docs/frontend.md](docs/frontend.md#limites-connues).

## Documentation détaillée

| Document | Contenu |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Composants, séquence d'un run, boucle Executor/Critic, mémoire, événements, stockage, décisions |
| [docs/api.md](docs/api.md) | Toutes les routes, formes JSON, exemples curl et PowerShell, WebSocket |
| [docs/configuration.md](docs/configuration.md) | Chaque variable d'environnement, défaut, usage |
| [docs/agents.md](docs/agents.md) | Rôle de chaque agent, étapes du pipeline, schéma du rapport, codes d'erreur |
| [docs/database.md](docs/database.md) | Tables, colonnes, migrations, requêtes d'exemple |
| [docs/failure-modes.md](docs/failure-modes.md) | Les 6 modes de défaillance : mécanisme, reproduction, tests |
| [docs/rapport-pdf.md](docs/rapport-pdf.md) | Structure du PDF, couleurs, repli HTML, WeasyPrint sous Windows |
| [docs/frontend.md](docs/frontend.md) | Pages, composants, flux de données, tokens de design |
| [docs/testing.md](docs/testing.md) | pytest, lint, scripts manuels, checklist de bout en bout |

## Auteur et encadrement

- **Auteur et développeur** : Ettiss Mohamed Rayen, étudiant en génie logiciel. Stage SMARTOVATE LTD (parcours AI & Agents), juin à juillet 2026 ; phase 4 achevée en décembre 2026.
- **Encadrement / entreprise d'accueil** : Abdelkhalek Bakkari, CEO & Founder, SMARTOVATE LTD.
- Dépôt : https://github.com/Rayenettiss/datamind-ai

## Licence

Non spécifiée : le dépôt ne contient pas de fichier `LICENSE`.
