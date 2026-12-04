# Configuration

Ce document liste **toutes** les variables d'environnement réellement lues par le code (recherche exhaustive de `os.getenv` / `os.environ` dans les fichiers Python et de `process.env` / `NEXT_PUBLIC_` dans le frontend). Le modèle de fichier est [`.env.example`](../.env.example) ; le frontend a le sien : [`frontend/.env.local.example`](../frontend/.env.local.example).

Retour : [README](../README.md) · Voir aussi : [Architecture](architecture.md), [Dépannage](../README.md#dépannage)

## Sommaire

- [Mise en place](#mise-en-place)
- [Piège connu : variables placées uniquement dans `.env`](#piège-connu--variables-placées-uniquement-dans-env)
- [Variables du backend](#variables-du-backend)
- [Variable du frontend](#variable-du-frontend)
- [Variables tierces et variables de test](#variables-tierces-et-variables-de-test)
- [Variable présente dans `.env.example` mais jamais lue](#variable-présente-dans-envexample-mais-jamais-lue)

## Mise en place

```powershell
# Windows (PowerShell)
Copy-Item .env.example .env
Copy-Item frontend\.env.local.example frontend\.env.local
```

```bash
# macOS / Linux
cp .env.example .env
cp frontend/.env.local.example frontend/.env.local
```

Le fichier `.env` (ignoré par git) est chargé par `python-dotenv` (`load_dotenv()`) depuis `db.py`, `embeddings.py` et `agents/pipeline.py`. Les variables d'environnement déjà définies dans le shell restent prioritaires sur `.env` (comportement par défaut de `load_dotenv`).

Seules **trois** variables sont indispensables pour un vrai run : `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`. Tout le reste a une valeur par défaut qui fonctionne pour un poste de développement local (Redis et PostgreSQL sur `localhost`, stockage local).

## Piège connu : variables placées uniquement dans `.env`

Vérifié expérimentalement (copie du dépôt avec un `.env` contenant des valeurs non par défaut, sans variable équivalente dans le shell) : à cause de l'ordre des imports, `load_dotenv()` est appelé **après** que certains modules ont déjà lu leur variable.

| Variable | Lue au moment de l'import dans | Prise en compte depuis `.env` seul ? |
|---|---|---|
| `SANDBOX_TIMEOUT_SECONDS` | `sandbox/run_in_sandbox.py` | **Non** (la valeur par défaut est conservée) |
| `SANDBOX_MEMORY_LIMIT` | `sandbox/run_in_sandbox.py` | **Non** |
| `SANDBOX_ALLOW_PIP` | `sandbox/run_in_sandbox.py` | **Non** (même module, même ordre d'import ; non testé séparément) |
| `REDIS_URL` | `celery_app.py` (broker + backend) et `events.py` (publication) | **Non** pour ces deux modules |
| `REDIS_URL` | `api/main.py` (WebSocket `/stream`, route `/events`) | Oui |
| `CONTEXT_TOKEN_LIMIT` | `context_manager.py` | Oui |
| `PLAN_SIMILARITY_THRESHOLD` | `agents/pipeline.py` | Oui |
| `FRONTEND_ORIGINS` | `api/main.py` | Oui |
| Toutes les autres (clés Azure, `DATABASE_URL`, prix, stockage) | à l'appel, pas à l'import | Oui |

Conséquence pratique : tant que ce point n'est pas corrigé, **définissez `SANDBOX_*` et un `REDIS_URL` non standard dans l'environnement du shell** qui lance le worker et l'API, pas seulement dans `.env`. Avec les valeurs par défaut de `.env.example` (identiques aux défauts du code) rien ne change.

```powershell
# Windows (PowerShell) : à faire dans le terminal qui lance le worker Celery
$env:SANDBOX_TIMEOUT_SECONDS = "60"
$env:SANDBOX_MEMORY_LIMIT = "1g"
celery -A celery_app.celery_app worker --loglevel=info --pool=solo
```

```bash
# macOS / Linux
SANDBOX_TIMEOUT_SECONDS=60 SANDBOX_MEMORY_LIMIT=1g celery -A celery_app.celery_app worker --loglevel=info
```

## Variables du backend

La colonne « Requise » signifie : sans elle, un run réel ne peut pas aboutir.

### LLM (agents)

| Variable | Défaut dans le code | Lue dans | Requise | Rôle |
|---|---|---|---|---|
| `AZURE_OPENAI_API_KEY` | aucun | `agents/pipeline.py` (`build_llm_config`) ; repli de la clé d'embeddings dans `embeddings.py` | Oui | Clé API du modèle de chat. |
| `AZURE_OPENAI_ENDPOINT` | aucun | `agents/pipeline.py` (`build_llm_config`) | Oui | Passée à AG2 comme `base_url` avec `api_type: "openai"`. L'endpoint doit donc être **compatible client OpenAI** (le script `scripts/check_azure_connection.py` teste exactement ce chemin avec `OpenAI(base_url=...)`). Non vérifié avec de vraies clés dans le cadre de cette documentation. |
| `AZURE_OPENAI_DEPLOYMENT` | aucun | `agents/pipeline.py` (`build_llm_config`) | Oui | Nom du déploiement, passé comme `model`. Température fixée à 0 dans le code. |

### Embeddings et mémoire long terme

| Variable | Défaut dans le code | Lue dans | Requise | Rôle |
|---|---|---|---|---|
| `AZURE_OPENAI_EMBEDDING_ENDPOINT` | aucun | `embeddings.py` (`_get_client`) | Non bloquante | Endpoint Azure OpenAI classique (`https://<ressource>.openai.azure.com`) pour `AzureOpenAI(azure_endpoint=...)`. Sans lui, l'embedding échoue ; l'échec est capturé par le pipeline (avertissement dans `agent_logs`, run non bloqué). |
| `AZURE_OPENAI_EMBEDDING_API_KEY` | valeur de `AZURE_OPENAI_API_KEY` | `embeddings.py` | Non | Clé dédiée aux embeddings. |
| `AZURE_OPENAI_EMBEDDING_API_VERSION` | `2023-05-15` | `embeddings.py` | Non | Version d'API Azure pour les embeddings. |
| `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | `text-embedding-3-small` | `embeddings.py` (`embed_text`) | Non | Déploiement d'embeddings. La colonne `plan_embeddings.embedding` est un `VECTOR(1536)` : le modèle doit produire 1536 dimensions. |
| `PLAN_SIMILARITY_THRESHOLD` | `0.75` | `agents/pipeline.py` (`SIMILARITY_THRESHOLD`) | Non | Seuil de similarité cosinus (strictement supérieur) pour réutiliser un plan passé. |

### Base de données, Redis, CORS

| Variable | Défaut dans le code | Lue dans | Requise | Rôle |
|---|---|---|---|---|
| `DATABASE_URL` | si absente : `postgresql://postgres:datamind@localhost:5432/datamind` (équivalent, via `DB_CONFIG` codé en dur dans `db.py`) | `db.py` (`get_connection`) | Non | URL de connexion PostgreSQL. Prime sur `DB_CONFIG` quand elle est définie. |
| `REDIS_URL` | `redis://localhost:6379/0` | `celery_app.py` (broker et backend de résultats), `events.py` (historique + pub/sub), `api/main.py` (lecture de l'historique, WebSocket) | Non | Une seule instance Redis sert au broker, au backend de résultats et aux événements. Voir le [piège `.env`](#piège-connu--variables-placées-uniquement-dans-env). |
| `FRONTEND_ORIGINS` | `http://localhost:3000` | `api/main.py` (CORS) | Non | Origines autorisées, séparées par des virgules. À adapter si le frontend n'est pas sur `localhost:3000` (voir le dépannage CORS du README). |

### Stockage

| Variable | Défaut dans le code | Lue dans | Requise | Rôle |
|---|---|---|---|---|
| `STORAGE_BACKEND` | `local` | `storage/__init__.py` (`get_storage`) | Non | `local` ou `azure`. Azure n'est choisi que si `STORAGE_BACKEND=azure` **et** `AZURE_STORAGE_CONNECTION_STRING` est non vide ; sinon repli silencieux sur le stockage local. |
| `LOCAL_STORAGE_DIR` | `storage_data` | `storage/local.py` | Non | Racine du stockage local. Chemin relatif : résolu depuis le répertoire courant du processus. L'API et le worker doivent donc être lancés depuis la même racine, ou utiliser un chemin absolu. |
| `AZURE_STORAGE_CONNECTION_STRING` | aucun | `storage/__init__.py` | Seulement avec Azure | Chaîne de connexion du compte de stockage. |
| `AZURE_STORAGE_CONTAINER` | `datamind` dans le code ; `.env.example` propose `datamind-files` | `storage/__init__.py` | Non | Nom du conteneur (créé s'il n'existe pas, erreurs ignorées). |
| `AZURE_STORAGE_SAS_EXPIRY_MINUTES` | `60` | `storage/azure_blob.py` (`signed_url`) | Non | Durée de validité des URL SAS (lecture seule). Le backend Azure n'a pas été testé avec un vrai compte. |

### Suivi du coût

| Variable | Défaut dans le code | Lue dans | Requise | Rôle |
|---|---|---|---|---|
| `LLM_PRICE_INPUT_PER_1M` | `2.50` | `agents/usage.py` (`UsageTracker`) | Non | Prix en USD par million de tokens de prompt. Vide ou non numérique : `cost_usd` vaut `None` (affiché « Not tracked yet »). |
| `LLM_PRICE_OUTPUT_PER_1M` | `10.00` | `agents/usage.py` | Non | Prix en USD par million de tokens de complétion. Même règle. |

Le coût est calculé (`tokens × prix configurés`), ce n'est pas la facturation Azure.

### Sandbox et contexte

| Variable | Défaut dans le code | Lue dans | Requise | Rôle |
|---|---|---|---|---|
| `SANDBOX_TIMEOUT_SECONDS` | `30` | `sandbox/run_in_sandbox.py` (`TIMEOUT_SECONDS`) | Non | Durée maximale d'une exécution. Une valeur non entière fait échouer l'import du module (`int(...)`). |
| `SANDBOX_MEMORY_LIMIT` | `512m` | `sandbox/run_in_sandbox.py` (`MEMORY_LIMIT`) | Non | Passée à `docker run --memory` et `--memory-swap`. |
| `SANDBOX_ALLOW_PIP` | vide (faux) | `sandbox/run_in_sandbox.py` (`ALLOW_PIP`) | Non | `true` (insensible à la casse) autorise `pip install` des modules manquants et active le réseau du conteneur pour cette exécution. |
| `CONTEXT_TOKEN_LIMIT` | `100000` | `context_manager.py` (`TOKEN_LIMIT`) | Non | Budget de tokens d'un prompt avant troncature. Une valeur non entière fait échouer l'import. |

## Variable du frontend

| Variable | Défaut dans le code | Lue dans | Requise | Rôle |
|---|---|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | `frontend/lib/api.ts` (`API_BASE_URL`) | Non | URL de base de l'API. Intégrée au bundle **au démarrage** de Next.js : redémarrer `npm run dev` après modification. L'URL WebSocket en est dérivée (`http` devient `ws`, `https` devient `wss`). |

## Variables tierces et variables de test

| Variable | Lue par | Rôle |
|---|---|---|
| `WEASYPRINT_DLL_DIRECTORIES` | WeasyPrint (pas le code du projet) | Windows : dossier contenant les DLL GTK/Pango, par exemple `C:\msys64\mingw64\bin`. Doit être définie dans l'environnement du **worker Celery**, qui est le processus qui génère le PDF. Voir [rapport-pdf.md](rapport-pdf.md#installer-weasyprint-sous-windows). |
| `DATAMIND_REAL_DOCKER` | `tests/test_sandbox.py` | `1` active le test optionnel qui exécute un vrai conteneur (`test_real_docker`). |
| Variables positionnées par `tests/conftest.py` | tests | `AZURE_OPENAI_API_KEY=test`, `AZURE_OPENAI_ENDPOINT=https://example.invalid/`, `AZURE_OPENAI_DEPLOYMENT=gpt-4o`, `AZURE_OPENAI_EMBEDDING_ENDPOINT=https://example.invalid/`, `STORAGE_BACKEND=local` (via `setdefault`, donc sans écraser votre environnement). |

## Variable présente dans `.env.example` mais jamais lue

| Variable | Constat |
|---|---|
| `AZURE_OPENAI_API_VERSION` | Figure dans `.env.example` mais aucun code Python ne la lit : la configuration AG2 utilise `api_type: "openai"` avec `base_url`, sans version d'API. La renseigner n'a aucun effet. Le fichier `OAI_CONFIG_LIST.example` (format `api_type: azure`) n'est lui non plus référencé par aucun code. |
