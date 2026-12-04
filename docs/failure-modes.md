# Les 6 modes de défaillance du CDC

Le cahier des charges (CDC) identifie six « bugs » à anticiper, qui font la différence entre une démonstration et un système qui survit à une présentation en direct. Pour chacun : le risque, le mécanisme réellement implémenté (fichier et fonction), le code d'erreur, comment le reproduire à la main et le test automatisé associé.

Retour : [README](../README.md) · Voir aussi : [Agents (codes d'erreur)](agents.md#codes-derreur), [Architecture](architecture.md), [Tests](testing.md)

## Sommaire

- [Tableau récapitulatif](#tableau-récapitulatif)
- [1. Boucle infinie des agents](#1-boucle-infinie-des-agents)
- [2. Timeout ou dépassement mémoire du sandbox](#2-timeout-ou-dépassement-mémoire-du-sandbox)
- [3. Dépassement de la fenêtre de contexte](#3-dépassement-de-la-fenêtre-de-contexte)
- [4. Bibliothèques hallucinées](#4-bibliothèques-hallucinées)
- [5. Déconnexions WebSocket](#5-déconnexions-websocket)
- [6. Collisions de stockage](#6-collisions-de-stockage)
- [Statut de vérification](#statut-de-vérification)

Les commandes `python -c "..."` de ce document sont écrites pour fonctionner telles quelles dans bash et dans PowerShell (guillemets doubles à l'extérieur, simples à l'intérieur) ; lancez-les depuis la racine du dépôt, environnement virtuel activé.

## Tableau récapitulatif

| # | Défaillance | Mécanisme | Code d'erreur |
|---|---|---|---|
| 1 | Boucle infinie des agents | `LoopGuard` (`agents/loop_guard.py`) | `AGENT_LOOP` |
| 2 | Timeout / OOM du sandbox | `docker kill`, `docker rm -f`, limites mémoire (`sandbox/run_in_sandbox.py`) | `SANDBOX_TIMEOUT`, `SANDBOX_OOM` |
| 3 | Dépassement de contexte | Budget de tokens et troncature (`context_manager.py`) | aucun (avertissement) |
| 4 | Bibliothèques hallucinées | Liste fermée + pré-contrôle des imports (`sandbox/libraries.py`) | `MISSING_MODULE` (interne au sandbox) |
| 5 | Déconnexions WebSocket | Historique Redis + `seq` + reconnexion (`events.py`, `frontend/lib/`) | aucun |
| 6 | Collisions de stockage | Clés préfixées par `job_id` + écriture atomique (`storage/`) | aucun |

## 1. Boucle infinie des agents

**Risque.** L'Executor régénère le même code, l'erreur d'exécution est toujours la même, ou le Critic répète le même diagnostic : le pipeline consommerait des appels LLM jusqu'à la limite des tentatives, sans progresser.

**Mécanisme.** `agents/loop_guard.py`, classe `LoopGuard(window=3)`, appelée dans `agents/pipeline.py` :

- `check("code", texte)` : vrai si le hachage normalisé du code figure parmi les 3 derniers codes.
- `check("error", stderr)` et `check("critic", feedback)` : vrai si les 3 derniers hachages (celui-ci inclus) sont identiques.
- Normalisation avant hachage SHA-256 : espaces repliés, adresses `0x…` supprimées, chemins temporaires (`/tmp/...`, `C:\...\Temp\...`) remplacés, numéros de ligne (`line 12`) neutralisés.
- Les erreurs `TIMEOUT` et `OOM` du sandbox ne passent pas par `check("error")`.

Quand une boucle est détectée : événement `SYSTEM warning` (publié et journalisé avec la raison en français), sortie de boucle, statut `FAILED` avec `error_code = AGENT_LOOP` (priorité maximale), puis le Reporter produit un rapport d'échec.

**Reproduire.**

- Test unitaire du garde-fou, sans LLM ni Docker :

  ```bash
  python -c "from agents.loop_guard import LoopGuard; g = LoopGuard(); print([g.check('error', 'KeyError: x') for _ in range(3)], g.reason)"
  ```

  Résultat attendu : `[False, False, True]` et le message « La même erreur d'exécution s'est répétée 3 fois de suite… ».
- De bout en bout : soumettre un objectif qui référence une colonne inexistante (par exemple « calcule la moyenne de la colonne prix_ttc » sur un CSV sans cette colonne) peut faire répéter la même `KeyError` ; **non déterministe**, cela dépend de ce que génère le LLM, et non observé avec de vraies clés.

**Test automatisé.** `tests/test_loop_guard.py` (détection, normalisation) ; `tests/test_pipeline_failure_modes.py::test_identical_code_twice_is_loop` (pipeline complet simulé : `FAILED`, `AGENT_LOOP`, moins de 5 exécutions, avertissement `SYSTEM`).

## 2. Timeout ou dépassement mémoire du sandbox

**Risque.** Un script (boucle infinie, données trop volumineuses) bloque le worker ou épuise la mémoire de la machine ; sur timeout, `subprocess.run(..., timeout=...)` ne tue que la CLI `docker`, le conteneur continue d'exister.

**Mécanisme.** `sandbox/run_in_sandbox.py`, `run_in_sandbox()` :

- Conteneur nommé `datamind-{job_id[:8]}-{uuid}` avec le label `datamind=sandbox`, **sans `--rm`**, et les limites `--memory` et `--memory-swap` (= `SANDBOX_MEMORY_LIMIT`, 512m), `--pids-limit 256`, `--cpus 1`, `--network none`.
- Timeout (`SANDBOX_TIMEOUT_SECONDS`, 30 s) : `docker kill <nom>` puis retour `returncode=-1`, `error_code="TIMEOUT"`.
- OOM : code retour 137 ou `docker inspect -f {{.State.OOMKilled}}` égal à `true` : `error_code="OOM"` et message en français ajouté à `stderr`.
- Dans tous les cas, un `finally` exécute `docker rm -f <nom>` (erreurs ignorées).
- Le pipeline convertit en `SANDBOX_TIMEOUT` / `SANDBOX_OOM` si c'est le résultat de la dernière tentative (et transmet l'erreur au Critic, qui suggère d'échantillonner ou de vectoriser).

**Reproduire** (Docker démarré, image construite, depuis la racine du dépôt) :

- Timeout, via le script fourni (boucle infinie ; prend environ 30 s) :

  ```bash
  python scripts/check_sandbox_timeout.py
  ```

  Attendu : `error_code` valant `TIMEOUT`, `returncode` valant `-1`. Vérifier ensuite l'absence de conteneur résiduel : `docker ps -a --filter label=datamind=sandbox` doit être vide.
- OOM :

  ```bash
  python -c "from sandbox.run_in_sandbox import run_in_sandbox; r = run_in_sandbox('a = []\nwhile True:\n    a.append(bytearray(10**7))'); print(r['error_code'], r['returncode'])"
  ```

  Attendu : `OOM`. Non exécuté dans le cadre de cette documentation (pas de démon Docker disponible).
- Nettoyage manuel d'éventuels conteneurs orphelins : `docker container prune --filter label=datamind=sandbox`.

**Test automatisé.** `tests/test_sandbox.py` (avec `subprocess.run` simulé) : `test_timeout_kills_container`, `test_oom_137`, `test_oom_via_inspect`, `test_flags_and_rm` (pas de `--rm`, réseau coupé, `docker rm -f` appelé). `test_real_docker` est un test optionnel avec un vrai Docker (`DATAMIND_REAL_DOCKER=1`) qui n'exerce que le cas nominal. `tests/test_pipeline_failure_modes.py::test_timeout_every_attempt` vérifie `SANDBOX_TIMEOUT` et la présence du rapport.

## 3. Dépassement de la fenêtre de contexte

**Risque.** Un prompt (code long, `stdout` volumineux, trace d'erreur) dépasse la fenêtre du modèle et fait échouer l'appel.

**Mécanisme.** `context_manager.py` : `count_tokens` (tiktoken `o200k_base`, repli `len(texte) // 4` si l'encodage est indisponible), `truncate_to_tokens` (garde le début et la fin, insère `[... contenu tronqué, N tokens omis ...]`) et `enforce_token_budget` (seuil `CONTEXT_TOKEN_LIMIT`, 100 000 par défaut, lu à chaque appel). `agents/pipeline.py::_budgeted` l'applique aux prompts de l'Executor, du Critic et du Reporter et publie l'avertissement `Prompt truncated — exceeded token budget.` (événement et `agent_logs`). Le Reporter reçoit en outre `stdout` limité à 20 000 tokens et `stderr` à 5 000.

Écart avec le CDC : celui-ci décrivait une fenêtre glissante (10 derniers messages + message système + plan initial). L'implémentation actuelle n'a pas d'historique de conversation (chaque appel est un message unique) ; elle tronque le prompt courant au-delà du seuil. Le Planner n'est pas protégé par `_budgeted`.

**Reproduire.** Démarrer le worker avec un budget minuscule puis lancer une analyse :

```powershell
# Windows (PowerShell), dans le terminal du worker
$env:CONTEXT_TOKEN_LIMIT = "200"
celery -A celery_app.celery_app worker --loglevel=info --pool=solo
```

```bash
# macOS / Linux
CONTEXT_TOKEN_LIMIT=200 celery -A celery_app.celery_app worker --loglevel=info
```

Attendu : sur la page Live Run, des notes « EXECUTOR: Prompt truncated — exceeded token budget. » ; mêmes lignes `warning` dans `GET /runs/{job_id}/logs`. Le run lui-même risque d'échouer ou de produire un mauvais code (le prompt est tronqué à 200 tokens) : ce test sert à voir l'avertissement, pas à obtenir un bon rapport.

**Test automatisé.** `tests/test_context_manager.py` (pas de troncature sous le seuil ; troncature qui garde début et fin ; repli sans tiktoken) ; `tests/test_pipeline_failure_modes.py::test_context_overflow_warns` (avertissement publié avec `TOKEN_LIMIT=200`).

## 4. Bibliothèques hallucinées

**Risque.** L'Executor importe une bibliothèque absente de l'image Docker : `ModuleNotFoundError` en boucle.

**Mécanisme.**

- L'image (`sandbox/Dockerfile.sandbox`, `sandbox/requirements-sandbox.txt`) préinstalle 20 bibliothèques ; la liste, avec les correspondances nom d'import vers nom pip, est dans `sandbox/libraries.py` (`AVAILABLE_LIBRARIES`) et est injectée dans le prompt de l'Executor.
- Pré-contrôle (`find_missing_imports`, analyse `ast` ; la bibliothèque standard et `SyntaxError` sont ignorées) : avant de lancer Docker, `run_in_sandbox` renvoie `returncode=1`, `error_code="MISSING_MODULE"` et un `stderr` « ModuleNotFoundError: No module named '<x>' » suivi de la liste des bibliothèques. Le Critic reçoit ce message et demande une réécriture avec les bibliothèques disponibles.
- Si `SANDBOX_ALLOW_PIP=true` : le conteneur garde le réseau et exécute `pip install --quiet <paquets> && python script.py`.
- Un `ModuleNotFoundError` survenant malgré tout à l'exécution est aussi classé `MISSING_MODULE`.

**Reproduire.** Sans Docker, directement :

```bash
python -c "from sandbox.run_in_sandbox import run_in_sandbox; r = run_in_sandbox('import tensorflow as tf'); print(r['error_code'], r['stderr'])"
```

Attendu (vérifié) : `MISSING_MODULE`, le message « No module named 'tensorflow' » et la liste des bibliothèques disponibles, sans appel à Docker. De bout en bout : objectif demandant explicitement une bibliothèque hors liste (par exemple « utilise tensorflow »).

**Test automatisé.** `tests/test_libraries.py` (stdlib ignorée, `sklearn`/`PIL` acceptés, `tensorflow` signalé, `requirements-sandbox.txt` identique à `AVAILABLE_LIBRARIES`) ; `tests/test_sandbox.py::test_missing_import_without_docker` et `::test_runtime_modulenotfound`.

## 5. Déconnexions WebSocket

**Risque.** Réseau instable ou rafraîchissement de la page pendant un run : les événements émis pendant la coupure seraient perdus.

**Mécanisme.**

- `events.py::publish_event` : `INCR job-seq:{id}` donne `seq` ; dans une transaction Redis (`pipeline(transaction=True)`) : `RPUSH job-history:{id}`, `EXPIRE` 3600 s sur l'historique et le compteur, `PUBLISH job:{id}`.
- `GET /events/{job_id}` relit l'historique complet.
- Frontend : `useJobStream` se reconnecte avec un backoff exponentiel, rejoue l'historique à chaque ouverture, et `jobReducer` ignore les événements dont `seq` est déjà vu. Voir [frontend.md](frontend.md#flux-de-données-du-live-run).

Écart avec le CDC : le « buffer des événements non livrés » est en réalité l'historique complet de tous les événements, dédupliqués côté client.

**Reproduire.**

1. Lancer une analyse puis, sur la page Live Run, couper le réseau (outils de développement du navigateur, onglet Network, passer en « Offline ») ou fermer l'onglet ; la bannière « Reconnecting in Ns… » apparaît.
2. Rouvrir `/run/<job_id>` ou rétablir le réseau : l'état est reconstruit à partir de l'historique.
3. Vérifier côté Redis : `redis-cli LRANGE job-history:<job_id> 0 -1` et `redis-cli TTL job-history:<job_id>` (au plus 3600).

Dans les deux cas, l'API doit rester joignable ; ce scénario complet n'a pas été exécuté avec de vraies clés.

**Test automatisé.** `tests/test_events.py` (`seq` et `ts` présents, TTL de 3600 s sur les deux clés, transaction, `-1` en cas d'erreur, sérialisation `default=str`). La logique de reconnexion et de déduplication du frontend n'a pas de test automatisé : elle est vérifiée par lint et compilation TypeScript uniquement.

## 6. Collisions de stockage

**Risque.** Deux runs simultanés écrivent au même chemin et se corrompent mutuellement.

**Mécanisme.** `storage/base.py::validate_key` impose que toute clé commence par `<uuid>/` et refuse `..`, les chemins absolus, les antislash et les lettres de lecteur. `storage/local.py` écrit de façon atomique (fichier `.tmp` puis `os.replace`) et vérifie que le chemin résolu reste sous la racine. `AzureBlobStorage` écrit avec `overwrite=True` sur les mêmes clés préfixées. Le préfixe `job_id` étant unique par run, deux runs n'écrivent jamais au même endroit.

Écarts avec le CDC : pas de retry avec backoff exponentiel sur les opérations Blob (non implémenté) ; les « transactions Redis » ne concernent que la publication d'événements.

**Reproduire.**

```bash
python -c "from storage.base import validate_key; validate_key('../etc/passwd')"
```

Attendu : `ValueError`. Pour la concurrence : lancer deux analyses presque en même temps puis vérifier que `storage_data/<job_id_1>/` et `storage_data/<job_id_2>/` contiennent chacun leurs propres `report.*` et `charts/`.

**Test automatisé.** `tests/test_storage.py` (aller-retour, aucun `.tmp` résiduel, clés dangereuses rejetées, Azure non choisi sans chaîne de connexion).

## Statut de vérification

- Vérifié par tests automatisés (sans Azure, Docker ni base) : logique des six mécanismes ci-dessus, pipeline complet avec agents simulés.
- Vérifié manuellement dans un environnement cloud (Redis et PostgreSQL réels, sans Docker ni clés) : événements numérotés, TTL de l'historique, pré-contrôle `MISSING_MODULE`, validation des clés de stockage.
- Non vérifié : timeout/OOM avec un vrai conteneur, reprise WebSocket en conditions réelles, comportement avec un vrai LLM. Le code d'erreur `DOCKER_UNAVAILABLE` n'est pas détecté avec la CLI Docker 29.9.3 et un démon arrêté (voir [agents.md](agents.md#codes-derreur)).
