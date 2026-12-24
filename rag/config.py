"""settings loaded from .env (see .env.example)."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

load_dotenv(ROOT / ".env")

# an empty ANTHROPIC_API_KEY would shadow an `ant auth login` sign-in,
# so drop empty credential vars and let the sdk find the profile.
for _var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
    if os.environ.get(_var, None) == "":
        del os.environ[_var]


# azurite's public, well-known dev account (same string as .env.example); not a secret
AZURITE_CONNECTION_STRING = (
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
)


@dataclass(frozen=True)
class Settings:
    database_url: str
    llm_backend: str  # "ollama" (local, free) or "anthropic" (claude api)
    ollama_model: str
    ollama_host: str
    llm_model: str
    llm_effort: str
    embedding_model: str
    embedding_dim: int
    chunk_tokens: int
    chunk_overlap: int
    top_k: int
    dev_user_email: str
    docs_dir: Path
    redis_url: str
    blob_connection_string: str
    blob_account_url: str  # set in azure: blob access by managed identity instead of a connection string
    blob_container: str
    max_upload_mb: int
    retrieval_mode: str  # "vector" or "hybrid"
    rrf_k: int
    candidates_per_retriever: int  # top-N from each of vector and keyword search before fusion
    reranker: str  # "none", "base" or "ft"
    reranker_model: str
    reranker_ft_path: Path
    rerank_candidates: int  # how many fused candidates the cross-encoder rescores
    rerank_max_length: int
    rerank_device: str  # "" = auto


def load() -> Settings:
    return Settings(
        database_url=os.getenv("DATABASE_URL", "postgresql://rag:rag_local_pw@localhost:5432/rag"),
        llm_backend=os.getenv("LLM_BACKEND", "ollama").lower(),
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen3:8b"),
        ollama_host=os.getenv("OLLAMA_HOST", "http://localhost:11434"),
        llm_model=os.getenv("LLM_MODEL", "claude-opus-5-5"),
        llm_effort=os.getenv("LLM_EFFORT", "medium"),
        embedding_model=os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3"),
        embedding_dim=int(os.getenv("EMBEDDING_DIM", "1024")),
        chunk_tokens=int(os.getenv("CHUNK_TOKENS", "500")),
        chunk_overlap=int(os.getenv("CHUNK_OVERLAP", "50")),
        top_k=int(os.getenv("TOP_K", "5")),
        dev_user_email=os.getenv("DEV_USER_EMAIL", "dev@local"),
        docs_dir=ROOT / os.getenv("DOCS_DIR", "data/docs"),
        redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        blob_connection_string=os.getenv("AZURE_STORAGE_CONNECTION_STRING", AZURITE_CONNECTION_STRING),
        blob_account_url=os.getenv("AZURE_STORAGE_ACCOUNT_URL", ""),
        blob_container=os.getenv("BLOB_CONTAINER", "uploads"),
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "25")),
        retrieval_mode=os.getenv("RETRIEVAL_MODE", "hybrid").lower(),
        rrf_k=int(os.getenv("RRF_K", "60")),
        candidates_per_retriever=int(os.getenv("CANDIDATES_PER_RETRIEVER", "50")),
        reranker=os.getenv("RERANKER", "ft").lower(),
        reranker_model=os.getenv("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2"),
        reranker_ft_path=ROOT / os.getenv("RERANKER_FT_PATH", "ml/models/reranker-ft"),
        rerank_candidates=int(os.getenv("RERANK_CANDIDATES", "30")),
        rerank_max_length=int(os.getenv("RERANK_MAX_LENGTH", "512")),
        rerank_device=os.getenv("RERANK_DEVICE", ""),
    )


settings = load()
