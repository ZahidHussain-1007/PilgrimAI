import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.planning.api import router as planning_router
from app.api.chat import router as chat_router
from app.api.temple_suggest import router as temple_suggest_router


class UTF8JSONResponse(JSONResponse):
    media_type = "application/json; charset=utf-8"


app = FastAPI(
    title="PilgrimAI",
    default_response_class=UTF8JSONResponse,
)

# CORS. The Next.js app normally reaches this API server-side (the browser
# never calls it directly), so the default is closed. Set CORS_ALLOW_ORIGINS
# to a comma-separated allowlist when the browser does call it directly —
# e.g. a client-side fetch in a preview deployment.
_origins = [
    origin.strip()
    for origin in os.environ.get("CORS_ALLOW_ORIGINS", "").split(",")
    if origin.strip()
]
if _origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(planning_router)
app.include_router(chat_router)
app.include_router(temple_suggest_router)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/rag")
def health_rag():
    """Report whether the vector store is actually available.

    On a deployment without the ML stack this returns available=false and the
    temple agent answers from the curated dataset instead. Lets you confirm
    which mode a deployment is in without reading logs.
    """
    try:
        from app.services.temple_vector_store import (  # noqa: F401
            COLLECTION_NAME,
            QDRANT_PATH,
        )
    except Exception as exc:  # noqa: BLE001
        return {
            "available": False,
            "mode": "dataset-fallback",
            "reason": f"{type(exc).__name__}: {exc}",
        }
    return {
        "available": True,
        "mode": "vector-search",
        "collection": COLLECTION_NAME,
        "path": str(QDRANT_PATH),
    }