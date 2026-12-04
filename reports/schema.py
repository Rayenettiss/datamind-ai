# reports/schema.py
"""Schéma du rapport produit par le Reporter (contrat C8) et parsing tolérant."""
import json
import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

FALLBACK_WARNING = "Sortie du Reporter non conforme au schéma JSON"


class Metric(BaseModel):
    name: str
    value: str | int | float
    unit: str | None = None
    context: str | None = None


class Table(BaseModel):
    title: str = ""
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str | int | float | None]] = Field(default_factory=list)


class ChartRef(BaseModel):
    file: str
    caption: str = ""


class RiskFactor(BaseModel):
    factor: str
    description: str = ""
    impact: Literal["negative", "positive", "neutral"] = "neutral"


class ReporterReport(BaseModel):
    title: str = "Rapport d'analyse"
    executive_summary: str = ""
    status: Literal["success", "partial", "failure"] = "success"
    metrics: list[Metric] = Field(default_factory=list)
    tables: list[Table] = Field(default_factory=list)
    charts: list[ChartRef] = Field(default_factory=list)
    risk_factors: list[RiskFactor] = Field(default_factory=list)
    conclusions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


def _extract_json(text: str):
    """Bloc ```json, sinon plus grand objet {...} ; None si rien d'exploitable."""
    candidates = []
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if m:
        candidates.append(m.group(1))
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for cand in candidates:
        try:
            data = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(data, dict):
            return data
    return None


def _fallback(text: str, fallback_status: str, warnings: list[str]) -> tuple[dict, list[str]]:
    report = ReporterReport(
        title="Rapport d'analyse",
        executive_summary=(text or "").strip()[:2000],
        status=fallback_status if fallback_status in ("success", "partial", "failure") else "partial",
    )
    warnings.append(FALLBACK_WARNING)
    return report.model_dump(), warnings


def parse_reporter_output(
    text: str, available_charts: list[str], fallback_status: str = "partial"
) -> tuple[dict, list[str]]:
    """Retourne (rapport C8 en dict, avertissements). Ne fabrique jamais de métriques."""
    warnings: list[str] = []
    data = _extract_json(text or "")
    if data is None:
        return _fallback(text, fallback_status, warnings)

    # Impacts invalides → neutral (avant validation stricte)
    for rf in data.get("risk_factors") or []:
        if isinstance(rf, dict) and rf.get("impact") not in ("negative", "positive", "neutral"):
            rf["impact"] = "neutral"
    try:
        report = ReporterReport.model_validate(data)
    except ValidationError:
        return _fallback(text, fallback_status, warnings)

    allowed = set(available_charts or [])
    kept = []
    for chart in report.charts:
        if chart.file in allowed:
            kept.append(chart)
        else:
            warnings.append(f"Graphique inconnu ignoré : {chart.file}")
    report.charts = kept
    return report.model_dump(), warnings
