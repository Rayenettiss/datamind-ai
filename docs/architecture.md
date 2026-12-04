# Architecture

Ce document décrit les composants de DataMind AI, le déroulement complet d'un run, la boucle Executor/Critic, les trois niveaux de mémoire, le protocole d'événements, la disposition du stockage et les décisions de conception. Tout a été relu dans le code ; les écarts avec le cahier des charges (CDC) sont signalés.

Retour : [README](../README.md) · Voir aussi : [Agents](agents.md), [API](api.md), [Base de données](database.md), [Modes de défaillance](failure-modes.md)

## Sommaire

- [Composants](#composants)
- [Séquence complète d'un run](#séquence-complète-dun-run)
- [Boucle Executor / Critic](#boucle-executor--critic)
- [Mémoire à trois niveaux](#mémoire-à-trois-niveaux)
- [Protocole d'événements](#protocole-dévénements)
- [Disposition du stockage](#disposition-du-stockage)
- [Décisions de conception](#décisions-de-conception)

## Composants

| Composant | Technologie | Fichiers | Rôle |
|---|---|---|---|
| Frontend | Next.js 16, React 19 | `frontend/` | 4 écrans (Dashboard, New Analysis, Live Run, Report Preview) plus History. Voir [frontend.md](frontend.md). |
| API | FastAPI | `api/main.py` | Reçoit le fichier et l'objectif, met la tâche en file, expose résultats, historique, rapports et flux WebSocket. Voir [api.md](api.md). |
| Worker | Celery | `celery_app.py`, `tasks.py` | Exécute `run_analysis_task` : crée la ligne `runs`, lance le pipeline, enregistre l'échec fatal. |
| Pipeline | Python | `agents/pipeline.py` | Orchestre Planner, Executor, Critic, Reporter, le sandbox, le rapport et la persistance. |
| Agents | AG2 (`import autogen`) | `agents/planner.py`, `executor.py`, `critic.py`, `reporter.py` | Quatre `AssistantAgent`. Ils sont appelés via `generate_reply(messages=[...])`. Voir [agents.md](agents.md). |
| Garde-fous | Python | `agents/loop_guard.py`, `agents/usage.py`, `agents/errors.py`, `context_manager.py` | Détection de boucle, suivi tokens/coût, erreurs typées, budget de contexte. |
| Sandbox | Docker | `sandbox/` | Exécute le code généré dans un conteneur `datamind-sandbox` limité (mémoire, CPU, PIDs, sans réseau). |
| Événements | Redis | `events.py` | Pub/Sub en direct, historique rejouable (liste, TTL 1 h), compteur `seq`. |
| Persistance | PostgreSQL 16 (+ pgvector) | `db.py` | Tables `runs`, `agent_logs`, `plan_embeddings`. Voir [database.md](database.md). |
| Stockage | Local ou Azure Blob | `storage/` | Entrées, graphiques, `report.pdf`, `report.html`, `report.json`, rangés sous `{job_id}/`. |
| Rapports | Jinja2 + WeasyPrint | `reports/` | Schéma, rendu HTML, PDF. Voir [rapport-pdf.md](rapport-pdf.md). |

Une seule instance Redis (base 0 par défaut) sert à la fois de broker Celery, de backend de résultats Celery (`result_expires=86400`, soit 24 h) et de support aux événements.

```mermaid
flowchart LR
    FE["Frontend Next.js"] -->|"POST /analyse/"| API["API FastAPI"]
    FE <-->|"GET /result, /runs, /reports"| API
    FE <-.->|"WebSocket /stream/job_id"| API
    API -->|"apply_async task_id=job_id"| RD[("Redis")]
    RD --> W["Worker Celery"]
    W --> PIPE["run_pipeline"]
    PIPE --> AG["Agents AG2"]
    PIPE --> SB["Sandbox Docker"]
    PIPE --> REP["reports/ HTML + PDF"]
    REP --> ST[("Storage")]
    PIPE --> PG[("PostgreSQL")]
    PIPE -->|"publish_event"| RD
    RD -->|"pub/sub"| API
    API --> ST
    API --> PG
```

## Séquence complète d'un run

```mermaid
sequenceDiagram
    autonumber
    participant FE as Frontend
    participant API as API FastAPI
    participant RD as Redis
    participant CW as Worker Celery
    participant PL as run_pipeline
    participant AG as Agents AG2
    participant SB as Sandbox Docker
    participant ST as Storage
    participant PG as PostgreSQL

    FE->>API: POST /analyse/ (objective + file)
    API->>API: valide l'extension, écrit uploads/job_id/fichier
    API->>ST: copie best-effort job_id/input/fichier
    API->>RD: apply_async(task_id = job_id)
    API-->>FE: 200 {"job_id"}
    FE->>API: GET /result/job_id (état initial)
    FE->>API: WebSocket /stream/job_id
    API->>RD: SUBSCRIBE job:job_id
    RD->>CW: tâche run_analysis_task
    CW->>PG: create_run (status RUNNING)
    CW->>PL: run_pipeline(...)
    PL->>RD: PLANNER running (seq 1)
    PL->>PG: embed_text (Azure) puis search_similar_plans (top 3)
    PL->>AG: Planner.generate_reply
    PL->>RD: PLANNER done (+ éventuel context)
    PL->>AG: Executor.generate_reply (code Python)
    loop jusqu'à succès, boucle détectée ou max_retries
        PL->>SB: run_in_sandbox(code, fichier, artifacts_dir)
        SB-->>PL: stdout, stderr, returncode, error_code, artifacts
        alt returncode différent de 0
            PL->>AG: Critic.generate_reply (type + ligne + instructions)
            PL->>AG: Executor.generate_reply (code corrigé)
        end
    end
    PL->>RD: EXECUTOR done (seulement si succès)
    PL->>AG: Reporter.generate_reply (JSON)
    PL->>ST: graphiques, report.html, report.json, report.pdf
    PL->>RD: REPORTER done (report_available)
    opt run réussi
        PL->>PG: save_plan_embedding (mémoire long terme)
    end
    PL->>PG: update_run_usage puis finish_run (final_result)
    PL->>RD: PIPELINE_DONE (status, result)
    RD-->>API: message pub/sub
    API-->>FE: événements JSON via WebSocket
    FE->>API: GET /reports/job_id et /reports/job_id/pdf
    API->>ST: lecture du PDF
    API-->>FE: PDF
```

Points à retenir :

- Le `job_id` est un UUID généré par l'API et réutilisé comme `task_id` Celery, clé de la ligne `runs` et préfixe de stockage.
- La ligne `runs` est créée **dans la tâche Celery** (`tasks.py`), pas dans l'API : un job mis en file mais jamais consommé n'a pas de ligne en base (la route `/result/{job_id}` répond alors `PENDING`).
- Les écritures `log_agent_message` (une par étape terminée, plus avertissements) alimentent `agent_logs` pendant le run, en parallèle des événements Redis.
- Échec fatal (`PipelineError` : Docker absent, image manquante, erreur LLM hors Reporter) : le pipeline lève l'exception, `tasks.py` enregistre `FAILED` avec `final_result = {"error", "error_code", "details"}` et publie `PIPELINE_FAILED` (pas de `PIPELINE_DONE`). Voir la table des codes dans [agents.md](agents.md#codes-derreur).

## Boucle Executor / Critic

```mermaid
flowchart TD
    A["Executor écrit le code"] --> G1{"LoopGuard code : identique à l'un des 3 derniers ?"}
    G1 -->|"oui"| LOOP["AGENT_LOOP"]
    G1 -->|"non"| B["run_in_sandbox"]
    B --> C{"returncode = 0 ?"}
    C -->|"oui"| OK["Succès : DONE"]
    C -->|"non"| D{"error_code Docker absent ou image manquante ?"}
    D -->|"oui"| FATAL["PipelineError : arrêt immédiat, pas de rapport"]
    D -->|"non"| E{"LoopGuard erreur : même stderr 3 fois de suite ?"}
    E -->|"oui"| LOOP
    E -->|"non"| F["Critic analyse l'erreur et donne des instructions en langage naturel"]
    F --> H{"Critic répond TERMINATE ?"}
    H -->|"oui"| STOP["Arrêt de la boucle : FAILED"]
    H -->|"non"| I{"LoopGuard critic : même diagnostic 3 fois de suite ?"}
    I -->|"oui"| LOOP
    I -->|"non"| J["Executor corrige le script"]
    J --> G1
```

Règles exactes (`agents/pipeline.py`, `agents/loop_guard.py`) :

- `max_retries` vaut 5 (paramètre de `run_pipeline`, non exposé par l'API ni par une variable d'environnement). `attempt` compte les tentatives **échouées** ; le sandbox est lancé au plus 5 fois.
- Chaque exécution a son répertoire `attempt_N/` dans un dossier temporaire ; seuls les graphiques de la **dernière** tentative sont conservés pour le rapport.
- `TIMEOUT` et `OOM` du sandbox ne passent pas par la détection de boucle sur `stderr` (ils ont leurs propres codes) mais sont transmis au Critic comme n'importe quel échec. `MISSING_MODULE` est aussi transmis au Critic.
- Le Critic est **ignoré** (événement `CRITIC skipped`) quand la première exécution réussit.
- Priorité du code d'erreur final quand le résultat n'est pas un succès : `AGENT_LOOP` puis `SANDBOX_TIMEOUT` ou `SANDBOX_OOM` (dernière tentative) puis `MAX_RETRIES` (`attempt >= max_retries`) puis `EXECUTION_FAILED`.
- Le Reporter s'exécute **même après un échec** pour produire un rapport décrivant l'échec.

Particularité à connaître : après la 5e tentative échouée, le code appelle encore le Critic puis l'Executor une dernière fois (appels LLM facturés) avant de sortir de la boucle ; le script corrigé n'est jamais exécuté mais devient le champ `code` du résultat, alors que `sandbox_result` décrit l'exécution précédente.

## Mémoire à trois niveaux

| Niveau | Support | Contenu | Durée de vie |
|---|---|---|---|
| Court terme : contexte d'un appel | Prompt assemblé par `pipeline.py` | Objectif, nom du fichier, plan, code, stderr, feedback du Critic | Un appel LLM |
| Tâche : historique du run | PostgreSQL `runs` + `agent_logs` ; Redis (événements) | Statut, tokens, coût, `final_result`, un journal par étape | Permanent (Postgres) ; 1 h après le dernier événement (Redis) |
| Long terme : plans réussis | PostgreSQL `plan_embeddings` (pgvector) | Objectif, plan, résumé, embedding 1536 dimensions | Permanent |

**Court terme.** Chaque appel d'agent est un `generate_reply` avec un seul message utilisateur reconstruit par le pipeline : il n'y a pas de fenêtre glissante de 10 messages comme l'évoquait le CDC. Le contexte de l'Executor après un échec contient le feedback du Critic et le code précédent. Avant l'envoi, `_budgeted()` appelle `enforce_token_budget` (`context_manager.py`) pour les prompts de l'Executor, du Critic et du Reporter (pas du Planner) : au-delà de `CONTEXT_TOKEN_LIMIT` (100 000 tokens), le prompt est tronqué en gardant début et fin, avec un marqueur `[... contenu tronqué, N tokens omis ...]`, et un avertissement `Prompt truncated — exceeded token budget.` est publié et journalisé. Pour le Reporter, stdout est d'abord limité à 20 000 tokens et stderr à 5 000. Les tokens sont comptés avec tiktoken (`o200k_base`) ; si l'encodage ne peut pas être téléchargé, repli sur `len(texte) // 4` avec un avertissement dans les logs.

**Tâche.** `create_run` à l'entrée de la tâche, `log_agent_message` à chaque étape (`done`, `skipped`, `context`, `warning`), `update_run_usage` puis `finish_run` à la fin. C'est la source de vérité : `GET /result/{job_id}` s'appuie dessus quand le résultat Celery a expiré.

**Long terme.** Au début de chaque run : `embed_text(objectif)` puis `search_similar_plans(embedding, top_k=3, similarity_threshold=PLAN_SIMILARITY_THRESHOLD)`. La requête trie par distance cosinus (`<=>`), prend 3 lignes et ne garde que celles dont `1 - distance` est **strictement supérieure** au seuil (0,75 par défaut) ; le filtre est appliqué en Python après la requête. Les plans retenus sont injectés dans le prompt du Planner comme exemples (« adapte, ne recopie pas aveuglément ») et un événement `PLANNER context` est publié. À la fin, **seuls les runs réussis** sont indexés (`embed_text(plan + résumé)` puis `save_plan_embedding`), pour ne pas polluer les suggestions avec des plans en échec. Tout échec de cette mémoire (pas de clé d'embedding, extension absente, table absente) est capturé : un avertissement `SYSTEM` est écrit dans `agent_logs` et le run continue sans few-shot. Aucun index vectoriel n'est créé (un IVFFlat mal dimensionné retournait silencieusement zéro ligne sur un petit volume, voir le commentaire de `init_db`).

## Protocole d'événements

Chaque événement est un objet JSON publié par `events.publish_event(job_id, event)`. La fonction ajoute :

- `seq` : entier croissant par job, obtenu par `INCR job-seq:{job_id}` (le premier événement a `seq = 1`) ;
- `ts` : horodatage en secondes (flottant, `time.time()`).

Le même JSON est (dans une transaction Redis) ajouté à la liste `job-history:{job_id}`, a son TTL renouvelé à 3600 s (ainsi que `job-seq:{job_id}`), puis publié sur le canal `job:{job_id}`. Si Redis échoue, `publish_event` journalise et retourne `-1` : l'événement est perdu, le pipeline continue.

### Formes d'événements

| Événement | Forme (hors `seq`, `ts`) | Émis par |
|---|---|---|
| Début d'un agent | `{"agent": "PLANNER" \| "EXECUTOR" \| "CRITIC" \| "REPORTER", "status": "running"}` | pipeline |
| Contexte mémoire long terme | `{"agent": "PLANNER", "status": "context", "content": "N plan(s) similaire(s) trouvé(s) et injecté(s) en contexte."}` | pipeline |
| Fin du Planner | `{"agent": "PLANNER", "status": "done", "content": "<plan>"}` | pipeline |
| Fin de l'Executor (succès uniquement) | `{"agent": "EXECUTOR", "status": "done", "content": "<code>", "attempts": <échecs précédents>}` | pipeline |
| Critic ignoré | `{"agent": "CRITIC", "status": "skipped"}` | pipeline |
| Fin du Critic | `{"agent": "CRITIC", "status": "done", "content": "<feedback>", "attempts": <n>}` | pipeline |
| Fin du Reporter | `{"agent": "REPORTER", "status": "done", "content": "<executive_summary>", "report_available": true \| false}` | pipeline |
| Troncature du contexte | `{"agent": "EXECUTOR" \| "CRITIC" \| "REPORTER", "status": "warning", "content": "Prompt truncated — exceeded token budget."}` | pipeline |
| Boucle détectée | `{"agent": "SYSTEM", "status": "warning", "content": "<raison en français>"}` | pipeline |
| Fin du pipeline | `{"event": "PIPELINE_DONE", "status": "DONE" \| "FAILED", "result": { ...résultat complet... }}` | pipeline |
| Échec fatal | `{"event": "PIPELINE_FAILED", "error_code": "<CODE>", "error": "<message>"}` | `tasks.py` |

Exemple réel (run simulé avec de faux agents, relu via `GET /events/{job_id}`) :

```json
{"agent": "PLANNER", "status": "running", "seq": 1, "ts": 1796388109.03}
{"agent": "PLANNER", "status": "done", "content": "1. Lire\n2. Agréger", "seq": 2, "ts": 1796388109.06}
{"agent": "EXECUTOR", "status": "running", "seq": 3, "ts": 1796388109.07}
{"agent": "EXECUTOR", "status": "done", "content": "print('ok')", "attempts": 0, "seq": 4, "ts": 1796388109.29}
{"agent": "CRITIC", "status": "skipped", "seq": 5, "ts": 1796388109.30}
{"agent": "REPORTER", "status": "running", "seq": 6, "ts": 1796388109.32}
{"agent": "REPORTER", "status": "done", "content": "Trois produits analysés. Le produit B domine.", "report_available": true, "seq": 7, "ts": 1796388111.50}
{"event": "PIPELINE_DONE", "status": "DONE", "result": {"...": "voir api.md"}, "seq": 8, "ts": 1796388111.55}
```

Remarques :

- Un run en échec d'exécution (par exemple `MAX_RETRIES`) termine bien par `PIPELINE_DONE` avec `"status": "FAILED"` ; `PIPELINE_FAILED` est réservé aux exceptions fatales, où il n'y a **ni** `PIPELINE_DONE` **ni** rapport.
- Il n'y a pas d'événement `EXECUTOR done` quand toutes les tentatives échouent.
- Le Planner n'émet pas d'avertissement de troncature : son prompt n'est pas passé par `_budgeted()`.
- Les avertissements `SYSTEM` et de troncature sont des événements ordinaires : ils sont aussi conservés dans l'historique et donc rejoués.

### Rejeu après déconnexion

Le WebSocket (`/stream/{job_id}`) ne fait que relayer le Pub/Sub en direct : il n'envoie aucun historique. Le rattrapage se fait côté client : à chaque (re)connexion, le frontend appelle `GET /events/{job_id}` (liste complète, 1 h après le dernier événement) puis rejoue les événements dans son réducteur, qui ignore tout `seq` déjà vu. Détails dans [frontend.md](frontend.md#flux-de-données-du-live-run).

## Disposition du stockage

Clés (identiques en local et sur Azure ; toute clé doit commencer par `<uuid>/`, sans `..`, ni chemin absolu, ni antislash) :

| Clé | Contenu | Écrit par |
|---|---|---|
| `{job_id}/input/{nom_fichier}` | copie du fichier envoyé (best-effort, n'empêche pas le job) | API |
| `{job_id}/charts/{nom}.png` | graphiques conservés (dernière tentative) | pipeline |
| `{job_id}/report.html` | rapport HTML (toujours produit) | `reports/builder.py` |
| `{job_id}/report.json` | rapport structuré (schéma `ReporterReport`) | `reports/builder.py` |
| `{job_id}/report.pdf` | rapport PDF (si WeasyPrint disponible) | `reports/builder.py` |

En local, la racine est `storage_data/` (relative au répertoire de lancement, ou `LOCAL_STORAGE_DIR`) ; l'écriture est atomique (`*.tmp` puis `os.replace`). Hors du storage : l'API enregistre aussi le fichier d'entrée sous `uploads/{job_id}/{nom}` (chemin relatif transmis au worker, qui le lit pour le copier dans le sandbox), et le pipeline utilise un dossier temporaire `datamind-{job_id}-*` supprimé en fin de run. **L'API et le worker doivent donc partager le même système de fichiers et être lancés depuis la racine du dépôt.**

Avec `STORAGE_BACKEND=azure`, `AzureBlobStorage` écrit les mêmes clés dans un conteneur et sert des URL SAS en lecture ; ce backend est couvert par du code mais jamais exercé avec un vrai compte Azure. Le CDC demandait aussi un retry avec backoff exponentiel sur les opérations Blob : il n'est pas implémenté.

## Décisions de conception

| Décision | Raison |
|---|---|
| Routes `/analyse/` (avec slash final) et `/result/{job_id}` | Choix assumé et conservé ; le frontend utilise exactement ces chemins. |
| `create_run` à la frontière de la tâche Celery ; `run_pipeline` lève `PipelineError`, `tasks.py` enregistre `FAILED` | Séparer l'orchestration (qui échoue de façon typée) de la persistance de l'échec fatal. |
| Redis Pub/Sub pour le direct, liste Redis (TTL 1 h, numérotée) pour le rejeu, PostgreSQL comme trace permanente | Le direct est léger, le rejeu évite de perdre des événements, la base reste la référence. |
| Le Critic ne code jamais ; le Planner n'écrit jamais de Python ; seul l'Executor écrit du code | Séparation des rôles : un diagnostic en langage naturel rend l'erreur lisible et évite qu'un agent masque un bug. |
| L'Executor ne corrige pas préventivement et n'entoure pas son code de `try/except` | L'erreur réelle doit atteindre le Critic intacte. |
| Sandbox sans réseau par défaut ; `pip` seulement avec `SANDBOX_ALLOW_PIP=true` | Limiter ce que du code généré peut faire ; liste fermée de ~20 bibliothèques. |
| Pas de `--rm` ; `--name` + `--label datamind=sandbox` ; `docker rm -f` dans un `finally` | Pouvoir tuer et nettoyer un conteneur après un timeout (la CLI tuée ne tue pas le conteneur). |
| Le rapport ne fait jamais échouer un run ; repli HTML si le PDF est impossible ; repli de schéma si le JSON du Reporter est invalide | Le résultat de l'analyse prime sur sa mise en forme. |
| Le Reporter s'exécute même en cas d'échec | L'utilisateur obtient un rapport expliquant l'échec. |
| Mémoire long terme alimentée uniquement par les runs réussis | Ne pas réinjecter des plans qui ont échoué. |
| Pas d'index vectoriel | Scan séquentiel exact, instantané à petit volume. |
| « Critic ignoré » (aucune erreur) est distinct de « Critic terminé » | Exactitude de l'affichage : un Critic jamais appelé n'est pas un Critic réussi. |
| Frontend : variables CSS + valeurs arbitraires Tailwind, jamais de tokens dans la config Tailwind | Cohérence avec le fichier de design. Voir [frontend.md](frontend.md#règle-des-tokens-de-design). |
| Principe d'honnêteté : « Not tracked yet » quand une donnée est absente ; coût affiché comme estimé | Ne jamais fabriquer un chiffre. |
