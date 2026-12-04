# storage/__init__.py
import os
from functools import lru_cache

from storage.base import Storage
from storage.local import LocalStorage


@lru_cache(maxsize=1)
def get_storage() -> Storage:
    """Azure uniquement si STORAGE_BACKEND=azure ET une chaîne de connexion est fournie."""
    conn = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if os.getenv("STORAGE_BACKEND", "local").lower() == "azure" and conn:
        from storage.azure_blob import AzureBlobStorage

        return AzureBlobStorage(conn, os.getenv("AZURE_STORAGE_CONTAINER", "datamind"))
    return LocalStorage()


def reset_storage_cache() -> None:
    get_storage.cache_clear()
