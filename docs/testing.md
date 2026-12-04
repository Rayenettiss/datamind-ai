# Tests

Tests automatisés (pytest, lint et typage du frontend), scripts de vérification manuelle et checklist de bout en bout pour les trois cas d'usage.

Retour : [README](../README.md) · Voir aussi : [Modes de défaillance](failure-modes.md), [Frontend](frontend.md), [Configuration](configuration.md)

## Sommaire

- [Lancer les tests](#lancer-les-tests)
- [Couverture de chaque fichier de test](#couverture-de-chaque-fichier-de-test)
- [Frontend](#frontend)
- [Scripts manuels (`scripts/`)](#scripts-manuels-scripts)
- [Checklist de bout en bout](#checklist-de-bout-en-bout)

## Lancer les tests

Aucune clé Azure, aucun PostgreSQL, Redis ni Docker n'est nécessaire : les agents, le sandbox, Redis, la base et WeasyPrint sont simulés. `pytest.ini` restreint la collecte à `tests/` (`testpaths = tests`, `addopts = -q`).

```powershell
# Windows (PowerShell), environnement virtuel activé, depuis la racine du dépôt
pip install -r requirements-dev.txt
pytest
pytest tests\test_api.py              # un fichier
pytest tests\test_api.py -k result    # un sous-ensemble
```

```bash
# macOS / Linux
pip install -r requirements-dev.txt
pytest
pytest tests/test_pipeline_failure_modes.py -v
```

Résultat constaté pour cette documentation (Python 3.13, Linux) : **71 passés, 1 ignoré** en environ 30 s, avec quelques avertissements de dépréciation Pydantic venant de la bibliothèque AG2. Le projet cible Python 3.11 ; la suite n'a pas été relancée sous 3.11 dans ce travail. L'ignoré est `test_real_docker`, qui n'est exécuté qu'à la demande :

```powershell
# Windows : nécessite Docker démarré et l'image datamind-sandbox construite
$env:DATAMIND_REAL_DOCKER = "1"
pytest tests\test_sandbox.py::test_real_docker
```

```bash
DATAMIND_REAL_DOCKER=1 pytest tests/test_sandbox.py::test_real_docker
```

`tests/conftest.py` ajoute la racine du dépôt à `sys.path` et définit (avec `setdefault`) des valeurs factices pour les variables Azure et `STORAGE_BACKEND=local`.

## Couverture de chaque fichier de test

| Fichier | Ce qu'il vérifie |
|---|---|
| `tests/test_api.py` | Forme de `/runs` et validation de `limit` (0 et 101 donnent 400) ; `/stats` ; 400 sur `job_id` invalide pour 5 routes ; 404 d'un rapport ou PDF absent ; PDF servi avec `Content-Disposition` inline puis `attachment; filename="datamind-report-<id8>.pdf"` ; `/reports/{id}` (URL du PDF, `html_url` nul, rapport, graphiques, avertissements) et route des graphiques (nom invalide : 400) ; règles de `/result` (SUCCESS contenant un `FAILED`, base prioritaire sur `PENDING`, `FAILURE` préférant l'erreur de la base) ; `POST /analyse/` (extension refusée, nom nettoyé, tâche mise en file avec `task_id`, copie dans le storage) |
| `tests/test_pipeline_failure_modes.py` | Pipeline complet avec agents, sandbox, Redis et base simulés : succès au premier essai (Critic ignoré, PDF, usage estimé, `PIPELINE_DONE`), boucle de code identique (`AGENT_LOOP`), timeouts répétés (`SANDBOX_TIMEOUT` avec rapport), Docker indisponible (`PipelineError`), troncature de contexte (avertissement), Reporter sans JSON (repli et avertissement), WeasyPrint indisponible (HTML sans PDF) |
| `tests/test_sandbox.py` | `run_in_sandbox` avec `subprocess.run` simulé : timeout (`docker kill`, `TIMEOUT`), OOM (code 137 ou `docker inspect`), Docker introuvable, image absente, démon injoignable (code 125), import manquant sans appel Docker, `ModuleNotFoundError` à l'exécution, options de `docker run` (pas de `--rm`, réseau coupé, label, `docker rm -f`), copie et assainissement des graphiques, test réel optionnel |
| `tests/test_loop_guard.py` | Répétition de code, normalisation des espaces, fenêtre de 3 erreurs identiques, absence de faux positif sur des valeurs alternées, normalisation des adresses, chemins temporaires et numéros de ligne |
| `tests/test_libraries.py` | Stdlib ignorée, `sklearn` et `PIL` acceptés, `tensorflow` signalé, `SyntaxError` donne une liste vide, prompt de liste, `sandbox/requirements-sandbox.txt` identique à `AVAILABLE_LIBRARIES` |
| `tests/test_context_manager.py` | Pas de troncature sous le seuil, troncature en gardant début et fin (marqueur « tronqué »), repli sans tiktoken (`len // 4`) |
| `tests/test_events.py` | `seq` et `ts` ajoutés, transaction Redis, TTL de 3600 s sur l'historique et le compteur, retour `-1` en cas d'erreur, sérialisation de valeurs non JSON |
| `tests/test_embeddings_lazy.py` | L'import de `embeddings` ne dépend ni de l'environnement ni du réseau |
| `tests/test_report_schema.py` | JSON valide, JSON noyé dans du texte, sortie invalide (repli et avertissement), violation de schéma, graphique halluciné retiré, impact invalide ramené à `neutral` |
| `tests/test_pdf_report.py` | Sections et trois classes d'impact présentes dans le HTML, graphique en base64, « Non suivi », échappement du contenu, PDF commençant par `%PDF` (ignoré si WeasyPrint indisponible) |
| `tests/test_storage.py` | Aller-retour et absence de `.tmp`, `put_file`, 6 clés dangereuses rejetées (`..`, absolue, antislash, sans UUID, vide, lettre de lecteur), Azure non choisi sans chaîne de connexion |
| `tests/test_usage.py` | Delta des compteurs de l'agent (source `api`), estimation sans compteurs, source `mixed`, prix lus dans l'environnement, prix vide donnant un coût `None`, formes de réponse (dictionnaire, `None`), `LLM_ERROR`, totaux vides |
| `tests/fakes.py` | Utilitaires : `FakeAgent` (réponses scriptées, compteurs d'usage simulés) et `ScriptedSandbox` |

Non couverts par des tests automatisés : l'appel réel au LLM, Docker réel, PostgreSQL et pgvector réels (`db.py`), Redis réel, le backend Azure Blob, la reconnexion WebSocket et le réducteur du frontend.

## Frontend

```powershell
# Windows (PowerShell), depuis frontend/
npm run lint
npx tsc --noEmit
npm run build
```

```bash
cd frontend && npm run lint && npx tsc --noEmit && npm run build
```

`npm run lint` et `npx tsc --noEmit` ont été exécutés sans erreur. `npm run build` télécharge les polices Google (`next/font`) : il échoue hors ligne. Il n'y a pas de test unitaire frontend.

## Scripts manuels (`scripts/`)

Ces scripts ne sont pas collectés par pytest (ils ne commencent pas par `test_`, et `pytest.ini` limite la collecte à `tests/`). Lancez-les depuis la racine du dépôt ; chacun ajoute la racine à `sys.path`.

| Script | Commande | Ce qu'il fait | Prérequis |
|---|---|---|---|
| `check_azure_connection.py` | `python scripts/check_azure_connection.py` | Appel `OpenAI(base_url=AZURE_OPENAI_ENDPOINT)` avec un message simple ; teste la clé, l'endpoint et le déploiement du modèle de chat | `.env` avec les trois variables Azure |
| `check_db.py` | `python scripts/check_db.py` | Affiche le nombre de lignes de `plan_embeddings`, la base connectée et dix lignes | PostgreSQL démarré, pgvector installé |
| `check_embeddings.py` | `python scripts/check_embeddings.py` | Calcule un embedding et affiche sa taille (1536 attendu) | Variables d'embeddings |
| `check_sandbox_timeout.py` | `python scripts/check_sandbox_timeout.py` | Exécute une boucle infinie dans le sandbox : doit renvoyer `TIMEOUT` après `SANDBOX_TIMEOUT_SECONDS` | Docker démarré, image construite |
| `poc_two_agents.py` | `python scripts/poc_two_agents.py` | Preuve de concept historique : un Planner et un proxy AG2 sur un plan de CSV de ventes | Variables Azure |

`scripts/*.local.py` est ignoré par git : pratique pour des essais personnels.

## Checklist de bout en bout

Aucune de ces étapes n'a pu être exécutée dans l'environnement qui a servi à rédiger cette documentation (pas de clés Azure, pas de démon Docker). C'est la recette à dérouler sur la machine de développement ; cochez et notez les écarts.

### Avant de commencer

- [ ] Docker Desktop démarré ; `docker images datamind-sandbox` liste l'image.
- [ ] Conteneurs `datamind-redis` et `datamind-postgres` démarrés.
- [ ] `python scripts/check_azure_connection.py` répond ; `python scripts/check_embeddings.py` affiche 1536.
- [ ] API, worker Celery et frontend lancés (voir le README), depuis la même racine de dépôt.
- [ ] `python -m weasyprint --info` fonctionne dans l'environnement du worker (sinon le PDF sera remplacé par le HTML).

### Cas d'usage 1 : analyse de données

Fichier : un CSV de plusieurs centaines de lignes (colonnes numériques, une catégorielle). Objectif : « Calcule moyennes, médianes et corrélations, repère les valeurs aberrantes et produis au moins un graphique. »

- [ ] Live Run : Planner, Executor puis Reporter passent à « done » ; le Critic est « skipped » si le premier script réussit.
- [ ] Le détail Executor montre un script qui lit le fichier avec son nom exact et affiche `DATAMIND_METRICS=`.
- [ ] Redirection automatique vers l'historique à la fin ; durée totale notée (le CDC vise moins de 3 minutes pour moins de 50 000 lignes).
- [ ] `GET /reports/<job_id>` : `charts` non vide, `report.metrics` cohérent avec la sortie du script.
- [ ] Tokens et coût renseignés (coût marqué estimé) ; vérifier `tokens_source` dans `GET /runs/<job_id>/logs`.
- [ ] Un second run avec un objectif proche affiche une note de plan similaire dans les logs (événement `context`, ligne `context` dans `agent_logs`) : nécessite pgvector.

### Cas d'usage 2 : auto-débogage

Le système n'accepte pas de script fourni par l'utilisateur : l'auto-débogage s'exerce sur le script **généré par l'Executor**. L'Executor n'étant pas autorisé à se corriger avant le premier essai, une demande qui fait référence à des colonnes ou des opérations incorrectes provoque en général une vraie erreur.

- [ ] Objectif visant une colonne qui n'existe pas (par exemple « moyenne de la colonne prix_ttc » sur un CSV sans cette colonne) : le Critic apparaît « running » puis « done », son diagnostic nomme le type d'erreur (`KeyError`) et la ligne, l'Executor corrige, `attempts` > 0 dans le résultat.
- [ ] Le diagnostic du Critic ne contient pas de code.
- [ ] Objectif demandant une bibliothèque hors liste (« utilise tensorflow ») : erreur `MISSING_MODULE` renvoyée sans lancer Docker, le Critic demande une réécriture avec les bibliothèques disponibles.
- [ ] Cas d'échec définitif (par exemple un objectif impossible) : après 5 tentatives, `MAX_RETRIES`, ou `AGENT_LOOP` si la même erreur se répète 3 fois ; un rapport d'échec est quand même produit.

Les six types d'erreur attendus par le CDC (`SyntaxError`, `NameError`, `KeyError`, `ModuleNotFoundError`, `IndexError`, `ZeroDivisionError`) dépendent de ce que génère le LLM et ne peuvent pas être provoqués de façon déterministe par un objectif. Statut connu : le cas d'usage 2 a été validé sur **2 types d'erreur sur 6** pendant la phase 3 (le document de suivi du projet ne précise pas lesquels) ; les 4 autres restent à valider. Il n'existe pas non plus de diff avant/après du script corrigé (demandé par le CDC).

| Type d'erreur | Validé | Piste pour le provoquer (non garantie) |
|---|---|---|
| `KeyError` | à confirmer | Colonne inexistante dans l'objectif |
| `ModuleNotFoundError` | à confirmer | Bibliothèque hors liste dans l'objectif (chemin `MISSING_MODULE`) |
| `NameError`, `SyntaxError`, `IndexError`, `ZeroDivisionError` | à confirmer | Dépendent de la génération du LLM |

### Cas d'usage 3 : génération de rapport PDF

- [ ] Le PDF s'ouvre dans l'iframe de Report Preview ; « Download PDF » télécharge `datamind-report-<id8>.pdf`.
- [ ] Sections présentes : page de garde, Executive Summary, Métriques clés, Graphiques, Anomalies & Risk Factors, Conclusions et Limites, Annexe ([structure](rapport-pdf.md#structure-du-pdf)).
- [ ] Facteurs de risque colorés : rouge « Risk », vert « Favorable », orange « Watch » (dans le PDF et dans le tableau de la page).
- [ ] Temps de génération du rapport noté (le CDC vise moins de 30 s pour moins de 10 000 lignes).
- [ ] Repli HTML : lancer le worker sans les DLL GTK (ou avant installation de MSYS2) ; la page affiche l'HTML avec la note « PDF rendering unavailable on the server », le bouton de téléchargement est désactivé, et `report_warnings` contient l'avertissement WeasyPrint.
- [ ] Un run `FAILED` (cas ci-dessus) produit tout de même un rapport décrivant l'échec.

### Contrôles transverses

- [ ] Reconnexion : couper le réseau du navigateur pendant un run, observer « Reconnecting in Ns… », rétablir, vérifier que l'état se reconstruit ; recharger la page en cours de run.
- [ ] Docker arrêté avant de lancer un run : noter le comportement. Selon la version de la CLI, l'erreur peut ne pas être reconnue comme `DOCKER_UNAVAILABLE` (voir [agents.md](agents.md#codes-derreur)).
- [ ] Après un timeout : `docker ps -a --filter label=datamind=sandbox` ne liste aucun conteneur.
- [ ] Deux analyses lancées en parallèle : deux dossiers `storage_data/<job_id>/` distincts et complets.
