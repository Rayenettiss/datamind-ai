# storage/azure_blob.py
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from storage.base import Storage, validate_key


class AzureBlobStorage(Storage):
    def __init__(self, conn_str: str, container: str):
        # Import paresseux : azure-storage-blob n'est requis qu'avec ce backend
        from azure.storage.blob import BlobServiceClient

        self._service = BlobServiceClient.from_connection_string(conn_str)
        self._container_name = container
        self._container = self._service.get_container_client(container)
        try:
            self._container.create_container()
        except Exception:
            pass  # existe déjà (ou droits limités)

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        from azure.storage.blob import ContentSettings

        validate_key(key)
        self._container.upload_blob(
            name=key,
            data=data,
            overwrite=True,
            content_settings=ContentSettings(content_type=content_type),
        )
        return key

    def put_file(self, key: str, path, content_type: str = "application/octet-stream") -> str:
        return self.put_bytes(key, Path(path).read_bytes(), content_type)

    def get_bytes(self, key: str) -> bytes:
        validate_key(key)
        return self._container.download_blob(key).readall()

    def exists(self, key: str) -> bool:
        validate_key(key)
        return self._container.get_blob_client(key).exists()

    def local_path(self, key: str) -> Path | None:
        return None

    def signed_url(self, key: str, expires_minutes: int | None = None) -> str | None:
        from azure.storage.blob import BlobSasPermissions, generate_blob_sas

        validate_key(key)
        if expires_minutes is None:
            expires_minutes = int(os.getenv("AZURE_STORAGE_SAS_EXPIRY_MINUTES", "60"))
        client = self._container.get_blob_client(key)
        token = generate_blob_sas(
            account_name=self._service.account_name,
            container_name=self._container_name,
            blob_name=key,
            account_key=self._service.credential.account_key,
            permission=BlobSasPermissions(read=True),
            expiry=datetime.now(timezone.utc) + timedelta(minutes=expires_minutes),
        )
        return f"{client.url}?{token}"

    def list(self, prefix: str) -> list[str]:
        return sorted(b.name for b in self._container.list_blobs(name_starts_with=prefix))
