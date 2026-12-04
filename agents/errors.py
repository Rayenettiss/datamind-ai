# agents/errors.py
"""Erreurs métier du pipeline, avec un code stable exploitable par l'API et le frontend."""


class PipelineError(Exception):
    """Erreur fatale du pipeline (hors échec « normal » du script analysé)."""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message
        self.details = details

    def to_dict(self) -> dict:
        return {"error": self.message, "error_code": self.code, "details": self.details}
