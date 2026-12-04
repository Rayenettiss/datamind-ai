# Rapport PDF

Génération du rapport : JSON structuré du Reporter, rendu HTML (Jinja2), conversion PDF (WeasyPrint) avec repli HTML, et installation de WeasyPrint sous Windows.

Retour : [README](../README.md) · Voir aussi : [Agents (schéma du rapport)](agents.md#schéma-reporterreport), [API (routes de rapport)](api.md#get-reportsjob_id), [Frontend](frontend.md)

## Sommaire

- [Chaîne de génération](#chaîne-de-génération)
- [Structure du PDF](#structure-du-pdf)
- [Couleurs d'impact](#couleurs-dimpact)
- [Repli HTML](#repli-html)
- [Installer WeasyPrint sous Windows](#installer-weasyprint-sous-windows)
- [Générer un exemple](#générer-un-exemple)

## Chaîne de génération

| Étape | Fichier | Détail |
|---|---|---|
| 1. JSON du Reporter | `agents/reporter.py` | Bloc ```json respectant le schéma `ReporterReport` |
| 2. Analyse tolérante | `reports/schema.py` (`parse_reporter_output`) | Repli de schéma, graphiques inconnus retirés, impacts invalides ramenés à `neutral` |
| 3. Rendu HTML | `reports/pdf_report.py` (`render_report_html`) + `reports/templates/report.html.j2` | Jinja2 avec échappement automatique ; graphiques lus dans le dossier de la dernière tentative et incorporés en base64 (`data:image/png;base64,...`) |
| 4. PDF | `reports/pdf_report.py` (`html_to_pdf`) | Import paresseux de `weasyprint` ; `ImportError` ou `OSError` (GTK/Pango absents) deviennent `ReportRenderingUnavailable` |
| 5. Stockage | `reports/builder.py` (`build_and_store_report`) | Écrit `{job_id}/report.html`, `{job_id}/report.json`, puis `{job_id}/report.pdf` si possible |

La génération se fait dans le **processus du worker Celery** (pas dans l'API) : c'est lui qui a besoin de WeasyPrint et de ses bibliothèques système. Elle ne fait jamais échouer un run : toute exception devient un avertissement dans `report_warnings`.

## Structure du PDF

Format A4, marges de 2 cm, pied de page centré « Page X / Y ». Libellés en français, sauf « Executive Summary » et « Risk Factors » conservés en anglais dans les titres de section.

| Partie | Contenu |
|---|---|
| Page de garde (saut de page après) | « DataMind AI — Rapport d'analyse », titre du rapport, Objectif, Fichier source, Job ID, Date, Statut (pastille), Durée, Tentatives |
| 1. Executive Summary | `executive_summary` (3 à 5 phrases demandées au Reporter) |
| 2. Métriques clés | Tableau Nom / Valeur / Unité / Contexte (« Aucune métrique rapportée. » si vide), puis un sous-titre et un tableau pour chaque élément de `tables` |
| 3. Graphiques | Chaque graphique référencé dans `charts` et présent sur disque, avec légende ; « Aucun graphique disponible. » sinon |
| 4. Anomalies & Risk Factors | Tableau Facteur / Description / Impact (« Aucun facteur de risque rapporté. » si vide) |
| 5. Conclusions | Liste `conclusions` (« Aucune conclusion. » si vide), puis sous-section « Limites » (« Aucune limite signalée. ») |
| Annexe — Détails d'exécution | Tentatives (échecs avant le succès), code d'erreur (« Aucun »), tokens prompt / completion / total et coût estimé en USD (« Non suivi » si absents), plan, code exécuté |

Remarques :

- La pastille de statut de la page de garde reflète `report.status` (la déclaration du Reporter : Succès, Partiel, Échec), pas directement le statut technique du run.
- « Durée » est mesurée depuis le début du pipeline jusqu'à la construction du rapport.
- Le contenu venant du LLM est échappé (test `test_html_escapes_content`).

## Couleurs d'impact

Colonne « Impact » des Risk Factors (classes `impact-*` du gabarit) :

| `impact` | Libellé | Texte | Fond |
|---|---|---|---|
| `negative` | Risk | rouge `#b71c1c` | `#fdecea` |
| `positive` | Favorable | vert `#1b5e20` | `#e8f5e9` |
| `neutral` | Watch | orange `#e65100` | `#fff3e0` |

Les pastilles de statut utilisent les mêmes couleurs : Succès en vert, Partiel en orange, Échec en rouge. Le frontend reprend ces trois états avec ses propres variables CSS (`--color-impact-*`).

## Repli HTML

Si le PDF ne peut pas être produit :

- `html_to_pdf` lève `ReportRenderingUnavailable` (WeasyPrint non installé, ou bibliothèques GTK/Pango introuvables) : `report_pdf` vaut `null`, `report_html` est renseigné, et l'avertissement « PDF indisponible (WeasyPrint/GTK manquant) — rapport HTML disponible » est ajouté à `report_warnings`.
- Toute autre erreur de rendu PDF donne un avertissement « Échec du rendu PDF (…) — rapport HTML disponible ».
- L'API sert le HTML sur `GET /reports/{job_id}/html` ; `GET /reports/{job_id}` renvoie `pdf_url: null` et `html_url` renseigné.
- La page Report Preview affiche alors le HTML dans un iframe avec la note « PDF rendering unavailable on the server — HTML version shown », et le bouton « Download PDF » est désactivé.
- Particularité : `GET /runs` calcule `has_report` à partir du PDF seulement ; un run en repli HTML a donc `has_report = false` et n'affiche pas l'action « Download » dans les tableaux, mais sa page de détail montre bien le rapport HTML.

Test : `tests/test_pipeline_failure_modes.py::test_weasyprint_unavailable`.

## Installer WeasyPrint sous Windows

Le paquet Python `weasyprint` s'installe avec `pip install -r requirements.txt`, mais il charge à l'exécution les DLL de GTK3/Pango, absentes de Windows par défaut. Méthode MSYS2 :

1. Installer [MSYS2](https://www.msys2.org/), puis dans un terminal MSYS2 :

   ```bash
   pacman -S mingw-w64-x86_64-pango
   ```

2. Rendre les DLL visibles par Python : soit ajouter `C:\msys64\mingw64\bin` au `PATH`, soit définir `WEASYPRINT_DLL_DIRECTORIES` **dans le terminal du worker Celery** avant de le lancer :

   ```powershell
   $env:WEASYPRINT_DLL_DIRECTORIES = "C:\msys64\mingw64\bin"
   celery -A celery_app.celery_app worker --loglevel=info --pool=solo
   ```

3. Vérifier avec le même terminal (environnement virtuel activé) :

   ```powershell
   python -m weasyprint --info
   ```

   La commande doit afficher les versions de WeasyPrint et de ses composants sans erreur `OSError` ni « cannot load library ».

Sous macOS : `brew install pango` ; sous Debian/Ubuntu : `sudo apt install libpango-1.0-0 libpangoft2-1.0-0`. Si rien n'est installé, l'application reste fonctionnelle grâce au [repli HTML](#repli-html). Les étapes Windows ci-dessus suivent la documentation de WeasyPrint et n'ont pas été rejouées sur un poste Windows dans le cadre de ce document ; le rendu PDF a en revanche été vérifié sous Linux (WeasyPrint 70.0, Pango présent).

## Générer un exemple

Sans lancer de run, depuis la racine du dépôt et l'environnement virtuel activé (écrit `exemple.html`, et `exemple.pdf` si WeasyPrint est disponible) :

```powershell
# Windows (PowerShell)
@'
import pathlib
from reports.pdf_report import render_report_html, html_to_pdf, ReportRenderingUnavailable
report = {
    "title": "Exemple", "executive_summary": "Résumé de démonstration.", "status": "success",
    "metrics": [{"name": "Lignes", "value": 10, "unit": None, "context": None}],
    "tables": [], "charts": [],
    "risk_factors": [
        {"factor": "Valeurs manquantes", "description": "1 ligne", "impact": "negative"},
        {"factor": "Tendance", "description": "stable", "impact": "positive"},
        {"factor": "Prix", "description": "un point isolé", "impact": "neutral"},
    ],
    "conclusions": ["Exemple"], "limitations": [],
}
meta = {"job_id": "demo", "objective": "Démo", "source_file": "demo.csv", "attempts": 0,
        "error_code": None, "plan": "1. Lire", "code": "print(1)"}
html = render_report_html(meta, report, None)
pathlib.Path("exemple.html").write_text(html, encoding="utf-8")
try:
    pathlib.Path("exemple.pdf").write_bytes(html_to_pdf(html))
    print("PDF écrit")
except ReportRenderingUnavailable as e:
    print("PDF indisponible :", e)
'@ | python -
```

```bash
# macOS / Linux : même script Python, via un heredoc
python - <<'EOF'
# coller ici le script Python ci-dessus (entre @' et '@)
EOF
```

Une version équivalente de ce script a été exécutée sous Linux : elle produit un PDF valide (en-tête `%PDF-`). Les fichiers `*.pdf` et `*.png` sont ignorés par git (`.gitignore`).

Pour un rapport réel, lancez une analyse (voir « Premier test » dans le [README](../README.md#premier-test)) puis ouvrez `storage_data/<job_id>/report.pdf` ou `http://localhost:8000/reports/<job_id>/pdf`.
