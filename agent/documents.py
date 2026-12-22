"""upload, list and delete documents."""

import os
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile

from agent.deps import current_email, get_blob, get_queue, get_repo
from rag.config import settings

router = APIRouter(prefix="/documents", tags=["documents"])


def _user(repo, email: str) -> UUID:
    return repo.user_id(email)


def _doc_id(raw: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError:
        raise HTTPException(404, "document not found") from None


@router.post("", status_code=202)
async def upload(
    file: UploadFile,
    response: Response,
    email: str = Depends(current_email),
    repo=Depends(get_repo),
    blob=Depends(get_blob),
    queue=Depends(get_queue),
):
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"file is larger than {settings.max_upload_mb} MB")
    if not data.startswith(b"%PDF"):
        raise HTTPException(415, "only pdf files are accepted")

    user_id = _user(repo, email)
    title = os.path.basename((file.filename or "").replace("\\", "/")) or "document.pdf"

    existing = repo.find_by_title(user_id, title)
    if existing and existing["status"] != "failed":
        response.status_code = 200  # same file name already uploaded: nothing to do
        return existing
    if existing:  # a failed earlier upload: replace it
        old_path = repo.delete_document(user_id, UUID(existing["id"]))
        if old_path:
            blob.delete(old_path)

    document_id = uuid4()
    blob_path = f"{user_id}/{document_id}.pdf"
    blob.upload(blob_path, data)
    try:
        doc = repo.create_document(user_id, document_id, title, blob_path)
        queue.push({"document_id": str(document_id), "attempts": 0})
    except Exception as exc:
        repo.delete_document(user_id, document_id)
        blob.delete(blob_path)
        raise HTTPException(503, f"could not queue the document: {exc}") from exc
    return doc


@router.get("")
def list_documents(email: str = Depends(current_email), repo=Depends(get_repo)):
    return repo.list_documents(_user(repo, email))


@router.get("/{document_id}")
def get_document(document_id: str, email: str = Depends(current_email), repo=Depends(get_repo)):
    doc = repo.get_document(_user(repo, email), _doc_id(document_id))
    if doc is None:
        raise HTTPException(404, "document not found")
    return doc


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: str, email: str = Depends(current_email), repo=Depends(get_repo), blob=Depends(get_blob)
):
    blob_path = repo.delete_document(_user(repo, email), _doc_id(document_id))
    if blob_path is None:
        raise HTTPException(404, "document not found")
    blob.delete(blob_path)
    return Response(status_code=204)
