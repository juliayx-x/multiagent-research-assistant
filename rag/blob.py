"""file storage: azurite locally, azure blob in prod (same sdk)."""

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient

from rag.config import settings


class BlobStore:
    def __init__(self, connection_string: str | None = None, container: str | None = None):
        service = BlobServiceClient.from_connection_string(connection_string or settings.blob_connection_string)
        self._container = service.get_container_client(container or settings.blob_container)

    def ensure_container(self) -> None:
        try:
            self._container.create_container()
        except ResourceExistsError:
            pass

    def upload(self, path: str, data: bytes) -> None:
        self.ensure_container()
        self._container.upload_blob(path, data, overwrite=True)

    def download(self, path: str) -> bytes:
        return self._container.download_blob(path).readall()

    def delete(self, path: str) -> None:
        try:
            self._container.delete_blob(path)
        except ResourceNotFoundError:
            pass

    def ping(self) -> bool:
        try:
            self._container.get_container_properties()
        except ResourceNotFoundError:
            return True  # reachable; the container is created on first upload
        except Exception:
            return False
        return True
