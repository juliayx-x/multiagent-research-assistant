"""file storage: azurite locally, azure blob in prod (same sdk)."""

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient

from rag.config import settings


def make_service(connection_string: str | None, account_url: str) -> BlobServiceClient:
    """an explicit connection string wins, then AZURE_STORAGE_ACCOUNT_URL (azure: managed identity,
    no key anywhere), then the connection string setting (azurite locally)."""
    if connection_string is None and account_url:
        from azure.identity import DefaultAzureCredential  # only needed in azure

        return BlobServiceClient(account_url, credential=DefaultAzureCredential())
    return BlobServiceClient.from_connection_string(connection_string or settings.blob_connection_string)


class BlobStore:
    def __init__(self, connection_string: str | None = None, container: str | None = None):
        service = make_service(connection_string, settings.blob_account_url)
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
