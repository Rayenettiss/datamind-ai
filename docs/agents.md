# Agents et pipeline

Rôle et règles de chaque agent (les prompts sont résumés, pas recopiés : la source de vérité est le code), étapes du pipeline, schéma JSON du rapport et table des codes d'erreur.

Retour : [README](../README.md) · Voir aussi : [Architecture](architecture.md), [Modes de défaillance](failure-modes.md), [Rapport PDF](rapport-pdf.md)

## Sommaire

- [Vue d'ensemble](#vue-densemble)
- [Planner](#planner)
- [Executor](#executor)
- [Critic](#critic)
- [Reporter](#reporter)
- [Étapes du pipeline](#étapes-du-pipeline)
- [Schéma ReporterReport](#schéma-reporterreport)
- [Suivi des tokens et du coût](#suivi-des-tokens-et-du-coût)
- [Codes d'erreur](#codes-derreur)

## Vue d'ensemble

Les quatre agents sont des `autogen.AssistantAgent` (bibliothèque `ag2`, API compatible AutoGen 0.2) construits avec la même `llm_config` : le modèle, la clé et l'URL viennent de `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_API_KEY` et `AZURE_OPENAI_ENDPOINT` (`api_type: "openai"`, `temperature: 0`). Le pipeline les appelle via `UsageTracker.call(agent, [{"role": "user", "content": prompt}])`, qui appelle `agent.generate_reply(messages=...)`. Il n'y a pas de conversation multi-agents AG2 : c'est `agents/pipeline.py` qui enchaîne les appels.

| Agent | Fichier | Produit | Écrit du code ? |
|---|---|---|---|
| Planner | `agents/planner.py` | Plan en étapes numérotées | Jamais |
| Executor | `agents/executor.py` | Script Python | Oui, seul agent à le faire |
| Critic | `agents/critic.py` | Diagnostic d'erreur en langage naturel | Jamais |
| Reporter | `agents/reporter.py` | Rapport JSON structuré | Non |

## Planner

- Décompose la tâche en étapes numérotées simples ; chaque étape a un titre, une description et les colonnes du fichier concernées.
- **Ne génère jamais de code Python** ; plan sans détails d'implémentation.
- Reçoit l'objectif, précédé s'il y en a de 0 à 3 plans passés similaires (mémoire long terme, voir [architecture.md](architecture.md#mémoire-à-trois-niveaux)). Ne reçoit pas le contenu du fichier (ni lui ni l'Executor ne voient les colonnes réelles : seul le nom du fichier est transmis à l'Executor) ; le prompt lui demande pourtant d'indiquer « les colonnes du fichier concernées », qu'il ne peut donc que deviner à partir de l'objectif. Une colonne mal devinée se traduit en général par une erreur à l'exécution (par exemple `KeyError`) que traite la boucle Executor/Critic.
- Le prompt système lui demande d'écrire `TERMINATE` en fin de plan ; le pipeline ne retire pas ce mot du plan (voir [constats](../README.md#avancement-et-limites-connues)).

## Executor

- Écrit du Python avec **uniquement** les bibliothèques de `sandbox/libraries.py` (liste injectée dans le prompt via `available_libraries_prompt()`) et la bibliothèque standard.
- Doit lire le fichier sous le **nom exact** fourni (`pd.read_csv`, `pd.read_json`, `pd.read_excel` pour `.xlsx`), ne jamais inventer de données, et toujours afficher (`print`) les résultats finaux.
- Graphiques : `matplotlib.use("Agg")` avant `pyplot`, jamais `plt.show()`, `plt.savefig("chart_<slug>.png", dpi=120, bbox_inches="tight")` puis `plt.close()`, 6 graphiques au plus.
- Doit terminer par `print("DATAMIND_METRICS=" + json.dumps(metrics, ensure_ascii=False, default=str))` (dictionnaire des chiffres clés). Le Reporter s'appuie dessus.
- Règle sur les erreurs (conservée telle quelle de la phase 3) : ne jamais entourer le code de `try/except` pour masquer une erreur, et ne **jamais corriger de lui-même un bug avant la première exécution** : les erreurs réelles doivent atteindre le Critic.
- Répond uniquement avec un bloc ```python ; `extract_code` récupère le contenu du bloc (ou le texte entier à défaut).
- Après un échec, reçoit le feedback du Critic, un rappel du nom exact du fichier et le script précédent à corriger.

## Critic

- Reçoit le script en échec et sa sortie d'erreur (`stderr`) ; identifie **le type d'erreur** (SyntaxError, NameError, KeyError, ModuleNotFoundError, IndexError, ZeroDivisionError, etc.) **et la ligne** concernée.
- Donne des instructions de correction claires, **en langage naturel uniquement** ; il n'écrit jamais de code.
- `ModuleNotFoundError` / `MISSING_MODULE` : demande à l'Executor de réécrire le script avec les seules bibliothèques listées dans le message d'erreur.
- Timeout ou OOM : suggère de vectoriser, d'échantillonner ou de réduire le volume traité.
- Si le script s'est exécuté sans erreur, le prompt lui demande de répondre `TERMINATE` ; dans le pipeline, un feedback contenant `TERMINATE` arrête la boucle (le Critic n'est de toute façon appelé qu'après un échec).

## Reporter

- Reçoit : objectif, plan, `stdout` (tronqué à 20 000 tokens, peut contenir `DATAMIND_METRICS=<JSON>`), `stderr` (5 000 tokens), la liste exacte des fichiers graphiques disponibles, le statut final, le code d'erreur et le nombre de tentatives échouées.
- Répond **uniquement** par un bloc ```json respectant le [schéma ReporterReport](#schéma-reporterreport).
- `executive_summary` : 3 à 5 phrases, dans la langue de l'objectif.
- N'invente jamais de chiffres : chaque nombre cité vient de `stdout` ou des métriques ; sans donnée, les listes restent vides.
- `charts` : uniquement des fichiers de la liste fournie, noms exacts.
- `risk_factors` : anomalies, valeurs aberrantes, valeurs manquantes, qualité des données, échec d'exécution ; `impact` vaut `negative` (risque), `positive` (favorable) ou `neutral` (à surveiller).
- Règle du `returncode` : `returncode == 0` signifie toujours succès, même avec un `stdout` vide.
- Si des étapes ont échoué, il doit le dire dans le résumé et les facteurs de risque.

## Étapes du pipeline

`run_pipeline(objective, file_path, filename, job_id, max_retries=5)` dans `agents/pipeline.py` :

1. **Initialisation** : `UsageTracker`, `LoopGuard`, dossier temporaire `datamind-{job_id}-*` pour les artefacts (supprimé dans un `finally`).
2. **Mémoire long terme** : `embed_text(objectif)` puis `search_similar_plans` (top 3, seuil `PLAN_SIMILARITY_THRESHOLD`). Échec capturé (avertissement `SYSTEM` dans `agent_logs`). Si des plans sont trouvés : injection dans le prompt du Planner et événement `PLANNER context`.
3. **Planner** : événements `running` puis `done` (contenu = plan) ; log `done` avec tokens et durée.
4. **Executor** : prompt (objectif, nom du fichier, plan) passé par `_budgeted` ; extraction du code ; premier contrôle `LoopGuard("code")`.
5. **Boucle d'exécution** (au plus `max_retries` exécutions) : `run_in_sandbox(code, input_file_path, artifacts_dir=attempt_N, job_id)`.
   - `DOCKER_UNAVAILABLE` / `IMAGE_MISSING` du sandbox : `PipelineError` immédiate.
   - `returncode == 0` : événement `EXECUTOR done`, `CRITIC skipped` si c'était la première tentative ; sortie de boucle.
   - Sinon : `attempt += 1` ; `LoopGuard("error", stderr)` (sauf `TIMEOUT`/`OOM`) ; Critic ; arrêt si `TERMINATE` ; `LoopGuard("critic")` ; Executor corrige ; `LoopGuard("code")`.
6. **Statut et code d'erreur** : `DONE` si le dernier `returncode` vaut 0, sinon `FAILED` avec la priorité `AGENT_LOOP` > `SANDBOX_TIMEOUT`/`SANDBOX_OOM` > `MAX_RETRIES` > `EXECUTION_FAILED`. Le message `error` est la raison du garde-fou ou une phrase en français suivie des 500 derniers caractères de `stderr`.
7. **Reporter** (même en cas d'échec) : prompt, appel, retrait d'un éventuel `TERMINATE` final, `parse_reporter_output(texte, graphiques_disponibles, fallback_status)`. Une `PipelineError` du Reporter est rattrapée : résumé « Le Reporter n'a pas pu produire de synthèse (...) » et avertissement, sans faire échouer le run.
8. **Rapport** : copie des graphiques dans le storage, `build_and_store_report` (HTML, JSON, PDF si possible). Toute exception est transformée en avertissement : la génération du rapport ne fait jamais échouer le run.
9. **Résultat** : événement `REPORTER done` (`report_available`), assemblage du [résultat](api.md#forme-du-résultat-dun-run).
10. **Mémoire long terme** : si le run a réussi, `embed_text(plan + résumé)` puis `save_plan_embedding` (échec capturé).
11. **Persistance** (dans `run_pipeline`) : `update_run_usage`, `finish_run(status, résultat, error_code)`, événement `PIPELINE_DONE`. Le dossier temporaire est supprimé en dernier.

## Schéma ReporterReport

Défini par des modèles Pydantic dans `reports/schema.py`. Tous les champs ont une valeur par défaut, sauf ceux marqués obligatoires.

| Champ | Type | Défaut | Remarque |
|---|---|---|---|
| `title` | texte | `"Rapport d'analyse"` | |
| `executive_summary` | texte | `""` | 3 à 5 phrases demandées au Reporter |
| `status` | `success` \| `partial` \| `failure` | `success` | Statut déclaré par le Reporter ; c'est lui qui s'affiche sur la page de garde du PDF |
| `metrics` | liste de `{name, value, unit, context}` | `[]` | `name` et `value` obligatoires ; `value` : texte ou nombre ; `unit`, `context` : texte ou `null` |
| `tables` | liste de `{title, columns, rows}` | `[]` | `rows` : liste de lignes de texte, nombre ou `null` |
| `charts` | liste de `{file, caption}` | `[]` | `file` obligatoire ; doit figurer dans la liste fournie |
| `risk_factors` | liste de `{factor, description, impact}` | `[]` | `factor` obligatoire ; `impact` : `negative` \| `positive` \| `neutral` (défaut `neutral`) |
| `conclusions` | liste de textes | `[]` | |
| `limitations` | liste de textes | `[]` | |

Exemple :

```json
{
  "title": "Ventes par produit",
  "executive_summary": "Trois produits ont été analysés. Le produit B domine les ventes.",
  "status": "success",
  "metrics": [{"name": "Total ventes", "value": 1234.5, "unit": "EUR", "context": null}],
  "tables": [{"title": "Top", "columns": ["produit", "total"], "rows": [["B", 900]]}],
  "charts": [{"file": "chart_ventes.png", "caption": "Ventes"}],
  "risk_factors": [
    {"factor": "Valeurs manquantes", "description": "1 ligne", "impact": "negative"},
    {"factor": "Croissance", "description": "stable", "impact": "positive"},
    {"factor": "Prix", "description": "un outlier", "impact": "neutral"}
  ],
  "conclusions": ["B est leader"],
  "limitations": ["Échantillon réduit"]
}
```

Analyse tolérante de la réponse (`parse_reporter_output`) :

1. Cherche un bloc ```json (ou ```) puis, à défaut, le plus grand objet `{...}` du texte ; il faut un objet JSON valide.
2. Tout `impact` invalide devient `neutral` avant validation.
3. Validation Pydantic ; en cas d'échec, ou si aucun JSON n'est trouvé : **rapport de repli** (`title` « Rapport d'analyse », `executive_summary` = texte brut du Reporter tronqué à 2 000 caractères, listes vides, `status` = `success` ou `failure` selon l'exécution) et avertissement « Sortie du Reporter non conforme au schéma JSON ». Aucune métrique n'est jamais inventée.
4. Les graphiques absents de la liste réelle sont retirés avec l'avertissement « Graphique inconnu ignoré : <fichier> ».

## Suivi des tokens et du coût

`agents/usage.py` (`UsageTracker`) mesure chaque appel : tokens de prompt et de complétion (différence des compteurs `get_total_usage()` de l'agent AG2, source `api` ; si le delta est nul ou indisponible, estimation tiktoken, source `estimated`), durée en millisecondes, coût = `tokens × prix` (`LLM_PRICE_INPUT_PER_1M`, `LLM_PRICE_OUTPUT_PER_1M`, défauts 2,50 et 10,00 USD). `cost_usd` vaut `None` si un prix est vide. Source globale du run : `api`, `estimated` ou `mixed`.

Le chemin `api` (compteurs réels d'AG2) n'a pas été observé avec un vrai endpoint dans ce travail de documentation ; seul le chemin d'estimation et les compteurs simulés sont couverts par les tests.

## Codes d'erreur

Les codes visibles dans `runs.error_code` et `final_result.error_code` :

| Code | Cause | Levé dans | Ce que voit l'utilisateur |
|---|---|---|---|
| `AGENT_LOOP` | `LoopGuard` : code identique à l'un des 3 derniers, même `stderr` 3 fois de suite, ou même diagnostic du Critic 3 fois de suite | `agents/pipeline.py` (après `guard.check`) ; message de `agents/loop_guard.py` | Run `FAILED`. Avertissement `SYSTEM` en direct, bandeau rouge « The run failed » + code + raison en français, lien « View report » (un rapport d'échec est produit) |
| `SANDBOX_TIMEOUT` | Dernière tentative interrompue après `SANDBOX_TIMEOUT_SECONDS` | `pipeline.py` (priorité du code final) ; détecté par `sandbox/run_in_sandbox.py` (`TIMEOUT`) | Run `FAILED`, `error` : « Le script a dépassé le temps d'exécution maximal. » + fin de stderr ; rapport d'échec |
| `SANDBOX_OOM` | Dernière tentative tuée (code 137 ou `OOMKilled`) | idem (`OOM`) | Run `FAILED`, « Le script a dépassé la limite mémoire. » ; rapport d'échec |
| `MAX_RETRIES` | 5 tentatives échouées sans succès ni boucle détectée | `pipeline.py` | Run `FAILED`, « Nombre maximal de tentatives atteint sans exécution réussie. » + stderr ; rapport d'échec |
| `EXECUTION_FAILED` | Échec non classé (par exemple le Critic a répondu `TERMINATE` après un échec) | `pipeline.py` | Run `FAILED`, « L'exécution du script a échoué. » + stderr ; rapport d'échec |
| `DOCKER_UNAVAILABLE` | CLI `docker` introuvable, ou démon injoignable reconnu (retour 125 et message « cannot connect » / « error during connect ») | `sandbox/run_in_sandbox.py` puis `PipelineError` dans `pipeline.py` | Arrêt immédiat : `PIPELINE_FAILED`, bandeau d'erreur et toast, **pas de rapport**. Voir la limite de détection ci-dessous |
| `SANDBOX_IMAGE_MISSING` | Image `datamind-sandbox` absente (retour 125, « Unable to find image » / « No such image ») | idem | Arrêt immédiat comme ci-dessus ; construire l'image (voir README) |
| `LLM_ERROR` | Exception pendant `generate_reply` (réseau, clé, quota, déploiement) | `agents/usage.py` (`UsageTracker.call`) | Pour Planner, Executor, Critic : arrêt immédiat (`PIPELINE_FAILED`, pas de rapport), message de l'exception, par exemple « Connection error. » (constaté). Pour le Reporter : rattrapé, avertissement et résumé de substitution, le statut du run n'est pas modifié |
| `INTERNAL_ERROR` | Toute autre exception dans la tâche (base indisponible, bug) | `tasks.py` | Arrêt immédiat comme `DOCKER_UNAVAILABLE`, message = texte de l'exception |

Codes internes du sandbox (champ `sandbox_result.error_code`, jamais le code final du run tels quels) : `TIMEOUT`, `OOM`, `DOCKER_UNAVAILABLE`, `IMAGE_MISSING`, `MISSING_MODULE`. `MISSING_MODULE` (import hors liste détecté avant exécution, ou `ModuleNotFoundError` à l'exécution) est transmis au Critic comme un échec ordinaire ; s'il persiste, le run se termine en `AGENT_LOOP`, `MAX_RETRIES` ou `EXECUTION_FAILED`.

Limite de détection de Docker : la reconnaissance de `DOCKER_UNAVAILABLE` et `IMAGE_MISSING` repose sur le code retour 125 et sur des fragments de message de la CLI. Avec la CLI Docker 29.9.3 (Linux) et un démon arrêté, le retour observé est **1** avec le message « failed to connect to the docker API at unix:///var/run/docker.sock… » : `run_in_sandbox` renvoie alors `returncode=1, error_code=None`, le pipeline le traite comme un script en échec et passe par le Critic (jusqu'à `AGENT_LOOP` ou `MAX_RETRIES`) au lieu de s'arrêter proprement. Le comportement de Docker Desktop sous Windows n'a pas été vérifié ici ; en cas de doute, démarrez Docker Desktop avant de lancer le worker (voir le dépannage du README).
