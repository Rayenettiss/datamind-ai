# reports/builder.py
"""Construit le rapport (HTML + JSON + PDF si possible) et le range dans le storage."""
import json
import logging
from pathlib import Path

import reports.pdf_report as pdf_report
from reports.pdf_report import ReportRenderingUnavailable, render_report_html

log = logging.getLogger(__name__)

PDF_UNAVAILABLE_WARNING = "PDF indisponible (WeasyPrint/GTK manquant) — rapport HTML disponible"


def build_and_store_report(job_id: str, run_meta: dict, report: dict, charts_dir: Path | None, storage) -> dict:
    warnings: list[str] = []
    html = render_report_html(run_meta, report, charts_dir)

    html_key = storage.put_bytes(f"{job_id}/report.html", html.encode("utf-8"), "text/html; charset=utf-8")
    storage.put_bytes(
        f"{job_id}/report.json",
        json.dumps(report, ensure_ascii=False, default=str).encode("utf-8"),
        "application/json",
    )

    pdf_key = None
    try:
        # Appel via l'attribut du module pour permettre le patch dans les tests
        pdf_bytes = pdf_report.html_to_pdf(html)
        pdf_key = storage.put_bytes(f"{job_id}/report.pdf", pdf_bytes, "application/pdf")
    except ReportRenderingUnavailable as e:
        log.warning("PDF indisponible: %s", e)
        warnings.append(PDF_UNAVAILABLE_WARNING)
    except Exception as e:  # rendu PDF défaillant : on garde le HTML
        log.warning("Échec du rendu PDF: %s", e)
        warnings.append(f"Échec du rendu PDF ({e}) — rapport HTML disponible")

    return {"report_pdf": pdf_key, "report_html": html_key, "warnings": warnings}
