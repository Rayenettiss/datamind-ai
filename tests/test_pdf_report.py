# tests/test_pdf_report.py
import base64

import pytest

from reports.pdf_report import ReportRenderingUnavailable, html_to_pdf, render_report_html

# PNG 1x1 écrit à la main (pas de matplotlib)
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

REPORT = {
    "title": "Analyse test",
    "executive_summary": "Résumé exécutif.",
    "status": "success",
    "metrics": [{"name": "Total", "value": 10, "unit": "u", "context": "ctx"}],
    "tables": [{"title": "Tableau X", "columns": ["a", "b"], "rows": [[1, 2]]}],
    "charts": [{"file": "chart_a.png", "caption": "Légende A"}],
    "risk_factors": [
        {"factor": "f1", "description": "d1", "impact": "negative"},
        {"factor": "f2", "description": "d2", "impact": "positive"},
        {"factor": "f3", "description": "d3", "impact": "neutral"},
    ],
    "conclusions": ["Conclusion 1"],
    "limitations": ["Limite 1"],
}
META = {"job_id": "j", "objective": "Obj", "source_file": "f.csv", "attempts": 0,
        "error_code": None, "plan": "P", "code": "print(1)", "total_tokens": None, "cost_usd": None}


@pytest.fixture
def charts_dir(tmp_path):
    (tmp_path / "chart_a.png").write_bytes(PNG_1X1)
    return tmp_path


def test_html_contains_sections_and_impacts(charts_dir):
    html = render_report_html(META, REPORT, charts_dir)
    for heading in ("Executive Summary", "Métriques clés", "Graphiques", "Risk Factors",
                    "Conclusions", "Limites", "Annexe"):
        assert heading in html
    for cls in ("impact-negative", "impact-positive", "impact-neutral"):
        assert f'class="{cls}"' in html
    assert "data:image/png;base64," in html
    assert "Non suivi" in html
    assert "Tableau X" in html


def test_html_escapes_content(charts_dir):
    rep = {**REPORT, "executive_summary": "<script>x</script>"}
    assert "<script>x</script>" not in render_report_html(META, rep, charts_dir)


def test_pdf_bytes(charts_dir):
    pytest.importorskip("weasyprint")
    html = render_report_html(META, REPORT, charts_dir)
    try:
        pdf = html_to_pdf(html)
    except ReportRenderingUnavailable:
        pytest.skip("WeasyPrint indisponible")
    assert pdf.startswith(b"%PDF")
