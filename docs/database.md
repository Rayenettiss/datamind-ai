# Base de données

PostgreSQL 16, avec l'extension pgvector pour la mémoire long terme. Tout le code d'accès est dans `db.py` (psycopg2, `RealDictCursor`, une connexion par appel).

Retour : [README](../README.md) · Voir aussi : [Architecture](architecture.md#mémoire-à-trois-niveaux), [Configuration](configuration.md)

## Sommaire

- [Connexion](#connexion)
- [Création et migrations (`init_db`)](#création-et-migrations-init_db)
- [Table `runs`](#table-runs)
- [Table `agent_logs`](#table-agent_logs)
- [Table `plan_embeddings`](#table-plan_embeddings)
- [Fonctions de `db.py`](#fonctions-de-dbpy)
- [Requêtes d'exemple](#requêtes-dexemple)

## Connexion

`get_connection()` utilise `DATABASE_URL` si elle est définie, sinon une configuration codée en dur : hôte `localhost`, port 5432, base `datamind`, utilisateur `postgres`, mot de passe `datamind`. C'est la configuration du conteneur recommandé dans le README :

```powershell
# Windows (PowerShell)
docker run -d --name datamind-postgres -p 5432:5432 `
  -e POSTGRES_PASSWORD=datamind -e POSTGRES_DB=datamind pgvector/pgvector:pg16
```

```bash
# macOS / Linux
docker run -d --name datamind-postgres -p 5432:5432 \
  -e POSTGRES_PASSWORD=datamind -e POSTGRES_DB=datamind pgvector/pgvector:pg16
```

Console SQL :

```bash
docker exec -it datamind-postgres psql -U postgres -d datamind
```

## Création et migrations (`init_db`)

`init_db()` est appelé automatiquement au démarrage de l'API (hook `lifespan` de `api/main.py`) ; un échec est journalisé sans empêcher l'API de démarrer. Elle est idempotente (peut être relancée sans risque). Ordre :

1. `CREATE TABLE IF NOT EXISTS runs` et `agent_logs` (schéma d'origine, horodatages `TIMESTAMP`).
2. Colonnes de la phase 4 (`ADD COLUMN IF NOT EXISTS`) : `runs.prompt_tokens`, `completion_tokens`, `cost_usd`, `tokens_source`, `error_code` ; `agent_logs.prompt_tokens`, `completion_tokens`, `cost_usd`, `duration_ms`.
3. Passage des horodatages en `TIMESTAMPTZ` (`runs.started_at`, `runs.ended_at`, `agent_logs.created_at`). Les lignes existantes sont interprétées dans le fuseau horaire de la session au moment de la conversion.
4. Index `runs_started_at_idx ON runs (started_at DESC)`.
5. **Commit** : le cœur du schéma est validé ici, avant pgvector.
6. Dans une transaction séparée : `CREATE EXTENSION IF NOT EXISTS vector`, création de `plan_embeddings`, suppression de l'ancien index `plan_embeddings_cosine_idx` (`DROP INDEX IF EXISTS`), conversion de `created_at` en `TIMESTAMPTZ`. Si l'extension n'est pas installée (psycopg2.Error), la transaction est annulée, un message `[db] pgvector indisponible, mémoire long terme désactivée` est imprimé, et les tables `runs` / `agent_logs` restent opérationnelles.

Constat sur une instance PostgreSQL 16 sans pgvector : `runs` et `agent_logs` sont créées et migrées, `plan_embeddings` n'existe pas ; les runs fonctionnent, la mémoire long terme journalise un avertissement `SYSTEM` à chaque run (« pgvector similarity search failed… »).

## Table `runs`

Une ligne par analyse, créée au début de la tâche Celery.

| Colonne | Type | Remarques |
|---|---|---|
| `job_id` | `TEXT` PRIMARY KEY | UUID (identique au `task_id` Celery) |
| `source_file` | `TEXT` | Nom de base du fichier envoyé |
| `objective` | `TEXT` | Objectif en langage naturel |
| `status` | `TEXT` | `RUNNING` à la création, puis `DONE` ou `FAILED` |
| `started_at` | `TIMESTAMPTZ` | Défaut `NOW()` |
| `ended_at` | `TIMESTAMPTZ` | Renseigné par `finish_run` |
| `total_tokens` | `INTEGER` | Somme prompt + complétion du run |
| `final_result` | `JSONB` | [Résultat complet](api.md#forme-du-résultat-dun-run), ou `{"error", "error_code", "details"}` pour une erreur fatale |
| `prompt_tokens` | `INTEGER` | |
| `completion_tokens` | `INTEGER` | |
| `cost_usd` | `DOUBLE PRECISION` | `NULL` si les prix ne sont pas configurés ou si aucun appel n'a abouti |
| `tokens_source` | `TEXT` | `api`, `estimated`, `mixed` ou `NULL` |
| `error_code` | `TEXT` | Code d'erreur final (voir [agents.md](agents.md#codes-derreur)) ; `NULL` si succès |

Index : clé primaire, `runs_started_at_idx`.

## Table `agent_logs`

Un journal par étape terminée ou avertissement.

| Colonne | Type | Remarques |
|---|---|---|
| `id` | `SERIAL` PRIMARY KEY | |
| `job_id` | `TEXT` | Clé étrangère vers `runs(job_id)` |
| `agent_name` | `TEXT` | `PLANNER`, `EXECUTOR`, `CRITIC`, `REPORTER`, `SYSTEM` |
| `message_type` | `TEXT` | `done`, `skipped` (Critic non nécessaire), `context` (plans injectés), `warning` |
| `content` | `TEXT` | Plan, code, feedback, résumé, ou texte d'avertissement |
| `tokens_used` | `INTEGER` | Total de l'appel |
| `created_at` | `TIMESTAMPTZ` | Défaut `NOW()` |
| `prompt_tokens` | `INTEGER` | |
| `completion_tokens` | `INTEGER` | |
| `cost_usd` | `DOUBLE PRECISION` | |
| `duration_ms` | `INTEGER` | Durée de l'appel LLM |

Les lignes `SYSTEM` / `warning` correspondent à la mémoire long terme indisponible, aux boucles détectées et aux erreurs du Reporter.

## Table `plan_embeddings`

Mémoire long terme (créée seulement si pgvector est disponible).

| Colonne | Type | Remarques |
|---|---|---|
| `id` | `SERIAL` PRIMARY KEY | |
| `job_id` | `TEXT` | Clé étrangère vers `runs(job_id)` |
| `objective` | `TEXT` | Objectif du run réussi |
| `plan_text` | `TEXT` | Plan du Planner |
| `summary_text` | `TEXT` | Résumé exécutif du Reporter |
| `embedding` | `VECTOR(1536)` | Embedding de `plan + "\n\n" + résumé` (le modèle doit produire 1536 dimensions) |
| `created_at` | `TIMESTAMPTZ` | |

Aucun index vectoriel (voir [architecture.md](architecture.md#mémoire-à-trois-niveaux)). L'insertion convertit la liste Python en littéral `'[x,y,…]'::vector` (`_to_vector_literal`) : le littéral `ARRAY` par défaut de psycopg2 donnerait des similarités silencieusement fausses.

## Fonctions de `db.py`

| Fonction | Rôle |
|---|---|
| `init_db()` | Création et migrations (voir plus haut) |
| `create_run(job_id, source_file, objective)` | Insère la ligne `RUNNING` (`ON CONFLICT DO NOTHING`) |
| `finish_run(job_id, status, final_result, error_code=None)` | Statut final, `ended_at = NOW()`, `final_result` en JSON (`default=str`) |
| `log_agent_message(...)` | Insère un journal d'agent (tokens, coût, durée optionnels) |
| `update_run_usage(job_id, total_tokens, prompt_tokens, completion_tokens, cost_usd, tokens_source)` | Totaux d'usage du run |
| `get_run(job_id)` | Ligne `runs` ou `None` |
| `get_run_logs(job_id)` | `{"run", "logs"}` ou `None` |
| `list_runs(limit, offset, status)` | Page de runs + total ; durée calculée en SQL, `has_report` = `final_result->>'report_pdf' IS NOT NULL` |
| `get_stats()` | Compteurs et moyennes en une requête (`FILTER`) |
| `save_plan_embedding(...)` | Insère un plan réussi avec son embedding |
| `search_similar_plans(embedding, top_k=3, similarity_threshold=0.75)` | Top-k par distance cosinus ; garde `1 - distance` > seuil |
| `get_connection_diagnostics()` | Outil de diagnostic (base, adresse, nombre de lignes de `plan_embeddings`), appelé nulle part par défaut |

## Requêtes d'exemple

Toutes testées sur une base locale alimentée par un run simulé (sauf celles qui visent `plan_embeddings`, indisponible sans pgvector).

Derniers runs avec durée, tokens et coût :

```sql
SELECT job_id, status, error_code, total_tokens, cost_usd, tokens_source,
       ended_at - started_at AS duree
FROM runs ORDER BY started_at DESC LIMIT 5;
```

Journal d'un run :

```sql
SELECT agent_name, message_type, tokens_used, duration_ms
FROM agent_logs WHERE job_id = '<job_id>' ORDER BY created_at;
```

Consommation par agent pour un run :

```sql
SELECT agent_name, SUM(prompt_tokens) AS prompt, SUM(completion_tokens) AS completion,
       SUM(cost_usd) AS cout
FROM agent_logs WHERE job_id = '<job_id>' GROUP BY agent_name;
```

Répartition des échecs par code d'erreur :

```sql
SELECT error_code, COUNT(*) FROM runs WHERE status = 'FAILED'
GROUP BY error_code ORDER BY 2 DESC;
```

Runs ayant produit un PDF, avec le titre du rapport :

```sql
SELECT job_id, final_result->>'report_pdf' AS pdf, final_result->'report'->>'title' AS titre
FROM runs WHERE final_result->>'report_pdf' IS NOT NULL;
```

Plans mémorisés (pgvector requis) :

```sql
SELECT job_id, objective, created_at FROM plan_embeddings ORDER BY created_at DESC LIMIT 10;
```

Plans les plus proches d'un plan donné (similarité cosinus, pgvector requis) :

```sql
SELECT b.objective, 1 - (a.embedding <=> b.embedding) AS similarity
FROM plan_embeddings a JOIN plan_embeddings b ON a.id <> b.id
WHERE a.job_id = '<job_id>'
ORDER BY a.embedding <=> b.embedding LIMIT 3;
```

Le script `python scripts/check_db.py` affiche le nombre de lignes de `plan_embeddings` et la base ciblée (il échoue si la table n'existe pas).
