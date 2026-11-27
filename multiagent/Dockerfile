# ─────────────────────────────────────────────────────────────────────────────
# PilgrimAI backend image — FastAPI + embedded Qdrant + fastembed (ONNX)
#
# One image, two roles (PILGRIM_ROLE):
#   api     -> uvicorn                          (the long-running web service)
#   ingest  -> builds the vector index, exits   (pre-deploy or one-off job)
#
# No sentence-transformers / torch here on purpose: that wheel is ~800 MB and
# OOMs a 2 GB box *instead of* falling back, because the crash kills the
# process rather than raising an exception. fastembed needs no torch and
# produces the same 1024-dim vectors the collection schema expects.
# ─────────────────────────────────────────────────────────────────────────────

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Kolkata \
    PORT=8000

# libgomp1 — OpenMP, required by ONNX Runtime.  curl — health check.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first: editing code then does not rebuild this layer.
COPY requirements.txt requirements-deploy.txt ./
RUN pip install --no-cache-dir -r requirements-deploy.txt

COPY . .

# Mount point for the Render disk (index + sessions). Created so the image
# also runs standalone without a mounted volume.
RUN mkdir -p /data/qdrant /data/fastembed /data/state \
 && chmod +x /app/entrypoint.sh

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT}/health" || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
