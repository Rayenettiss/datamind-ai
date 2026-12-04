# tests/test_report_schema.py
import json

from reports.schema import FALLBACK_WARNING, parse_reporter_output

VALID = {
    "title": "Analyse des ventes",
    "executive_summary": "Les ventes progressent.",
    "status": "success",
    "metrics": [{"name": "Total", "value": 42, "unit": "k€", "context": None}],
    "tables": [{"title": "T", "columns": ["a"], "rows": [[1]]}],
    "charts": [{"file": "chart_a.png", "caption": "Ventes"}],
    "risk_factors": [{"factor": "Valeurs manquantes", "description": "3 %", "impact": "negative"}],
    "conclusions": ["ok"],
    "limitations": [],
}


def test_valid_json_block():
    text = "```json\n" + json.dumps(VALID) + "\n```"
    report, warnings = parse_reporter_output(text, ["chart_a.png"], "failure")
    assert warnings == []
    assert report["title"] == "Analyse des ventes"
    assert report["metrics"][0]["value"] == 42
    assert report["charts"][0]["file"] == "chart_a.png"


def test_json_embedded_in_prose():
    text = "Voici le rapport : " + json.dumps(VALID) + " Fin."
    report, warnings = parse_reporter_output(text, ["chart_a.png"], "failure")
    assert report["executive_summary"] == "Les ventes progressent."
    assert warnings == []


def test_invalid_output_falls_back():
    report, warnings = parse_reporter_output("Texte libre sans JSON.", [], "partial")
    assert report["title"] == "Rapport d'analyse"
    assert report["executive_summary"] == "Texte libre sans JSON."
    assert report["status"] == "partial"
    assert report["metrics"] == [] and report["charts"] == []
    assert FALLBACK_WARNING in warnings


def test_schema_violation_falls_back():
    bad = json.dumps({"title": "x", "status": "weird"})
    report, warnings = parse_reporter_output(bad, [], "failure")
    assert report["status"] == "failure"
    assert FALLBACK_WARNING in warnings


def test_hallucinated_chart_dropped():
    text = json.dumps({**VALID, "charts": [{"file": "chart_a.png", "caption": "a"}, {"file": "ghost.png", "caption": "b"}]})
    report, warnings = parse_reporter_output(text, ["chart_a.png"], "success")
    assert [c["file"] for c in report["charts"]] == ["chart_a.png"]
    assert any("ghost.png" in w for w in warnings)


def test_bad_impact_coerced_to_neutral():
    data = {**VALID, "risk_factors": [{"factor": "f", "description": "d", "impact": "catastrophic"}]}
    report, _ = parse_reporter_output(json.dumps(data), ["chart_a.png"], "success")
    assert report["risk_factors"][0]["impact"] == "neutral"
