"""the agent api. internal only: it trusts the X-User-Email header, so the phase 4 gateway
(which authenticates users) must be the only thing that can reach it.

run with: make api"""

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from agent import documents, query
from agent.deps import get_blob, get_queue, get_repo

WEB_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def create_app() -> FastAPI:
    app = FastAPI(title="research assistant agent")
    app.add_middleware(CORSMiddleware, allow_origins=WEB_ORIGINS, allow_methods=["*"], allow_headers=["*"])

    @app.get("/health")
    def health(repo=Depends(get_repo), queue=Depends(get_queue), blob=Depends(get_blob)):
        checks = {"db": repo.ping(), "redis": queue.ping(), "blob": blob.ping()}
        return {"status": "ok" if all(checks.values()) else "degraded", **checks}

    @app.get("/healthz")
    def healthz():
        """liveness: the process is up. touches no dependency, so a database outage does not restart it."""
        return {"status": "ok"}

    app.include_router(documents.router)
    app.include_router(query.router)
    return app


app = create_app()
