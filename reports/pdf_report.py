# reports/pdf_report.py
"""Rendu HTML (Jinja2) puis PDF (WeasyPrint, import paresseux) du rapport."""
import base64
import mimetypes
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

TEMPLATES_DIR = Path(__file__).parent / "templates"


class ReportRenderingUnavailable(RuntimeError):
    """WeasyPrint (ou ses dépendances système GTK/Pango) est indisponible."""


_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "j2"], default_for_string=True, default=True),
)


def _embed_charts(report: dict, charts_dir: Path | None) -> list[dict]:
    """Charge les graphiques référencés et les encode en base64 (data URI)."""
    out = []
    if not charts_dir:
        return out
    for chart in report.get("charts") or []:
        path = Path(charts_dir) / chart["file"]
        if not path.is_file():
            continue
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        out.append({"caption": chart.get("caption", ""), "src": f"data:{mime};base64,{b64}"})
    return out


def render_report_html(run_meta: dict, report: dict, charts_dir: Path | None) -> str:
    template = _env.get_template("report.html.j2")
    return template.render(
        meta=run_meta,
        report=report,
        charts=_embed_charts(report, charts_dir),
        generated_at=run_meta.get("date") or datetime.now().strftime("%d/%m/%Y %H:%M"),
    )


def html_to_pdf(html: str) -> bytes:
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as e:
        raise ReportRenderingUnavailable(str(e)) from e
    try:
        return HTML(string=html).write_pdf()
    except OSError as e:
        raise ReportRenderingUnavailable(str(e)) from e
