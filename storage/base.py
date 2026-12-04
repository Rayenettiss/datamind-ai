# storage/base.py
"""Interface de stockage des artefacts (entrées, graphiques, rapports)."""
import re
from abc import ABC, abstractmethod
from pathlib import Path

_UUID_PREFIX = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}/"
)


def validate_key(key: str) -> str:
    """Refuse les clés dangereuses : '..', absolues, antislash, hors <uuid>/."""
    if not isinstance(key, str) or not key:
        raise ValueError("Clé de stockage vide")
    if "\\" in key or key.startswith("/") or re.match(r"^[A-Za-z]:", key):
        raise ValueError(f"Clé de stockage invalide : {key!r}")
    if ".." in key.split("/"):
        raise ValueError(f"Clé de stockage invalide : {key!r}")
    if not _UUID_PREFIX.match(key):
        raise ValueError(f"La clé doit commencer par <job_id>/ : {key!r}")
    return key


class Storage(ABC):
    @abstractmethod
    def put_bytes(self, key: str, data: bytes, content_type: str) -> str: ...

    @abstractmethod
    def put_file(self, key: str, path, content_type: str) -> str: ...

    @abstractmethod
    def get_bytes(self, key: str) -> bytes: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def local_path(self, key: str) -> Path | None: ...

    @abstractmethod
    def signed_url(self, key: str, expires_minutes: int = 60) -> str | None: ...

    @abstractmethod
    def list(self, prefix: str) -> list[str]: ...
