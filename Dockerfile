# One image for the whole application: the React UI is built in stage 1 and served by FastAPI.

# ---- Stage 1: build the UI into /build/static (vite outDir is ../static) ----
FROM node:22-slim AS ui
WORKDIR /build/ui
COPY ui/package.json ui/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY ui/ ./
RUN npm run build

# ---- Stage 2: Python runtime ----
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf-cache
WORKDIR /app

RUN useradd --create-home --uid 10001 appuser

# CPU-only torch first, so sentence-transformers does not pull the CUDA wheels.
COPY requirements.txt ./
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch \
 && pip install -r requirements.txt

# Bake the reranker weights into the image so cold starts do not download them.
RUN python -c "from sentence_transformers import CrossEncoder; CrossEncoder('BAAI/bge-reranker-base', device='cpu')"

COPY config.py ingestion.py knowledge_graph.py hybrid_graph.py agents.py azure_store.py app.py redteam.py evaluation.py ./
COPY eval ./eval
COPY --from=ui /build/static ./static

RUN chown -R appuser:appuser /app /opt/hf-cache
USER appuser
EXPOSE 8000

# One worker per replica: scaling is done by Container Apps (KEDA), not by processes.
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
