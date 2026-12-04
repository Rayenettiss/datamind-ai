# storage/local.py
import os
from pathlib import Path

from storage.base import Storage, validate_key


class LocalStorage(Storage):
    def __init__(self, root: str | None = None):
        self.root = Path(root or os.getenv("LOCAL_STORAGE_DIR") or "storage_data").resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        validate_key(key)
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError(f"Clé hors du répertoire de stockage : {key!r}")
        return path

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Écriture atomique : fichier temporaire puis os.replace
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_bytes(data)
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink()
        return key

    def put_file(self, key: str, path, content_type: str = "application/octet-stream") -> str:
        return self.put_bytes(key, Path(path).read_bytes(), content_type)

    def get_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        try:
            return self._path(key).is_file()
        except ValueError:
            return False

    def local_path(self, key: str) -> Path | None:
        path = self._path(key)
        return path if path.is_file() else None

    def signed_url(self, key: str, expires_minutes: int = 60) -> str | None:
        return None

    def list(self, prefix: str) -> list[str]:
        base = (self.root / prefix).resolve()
        if self.root not in base.parents and base != self.root:
            return []
        if not base.exists():
            return []
        if base.is_file():
            return [prefix]
        return sorted(
            p.relative_to(self.root).as_posix()
            for p in base.rglob("*")
            if p.is_file() and not p.name.endswith(".tmp")
        )
