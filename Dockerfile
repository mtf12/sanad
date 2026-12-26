# Image of the Sanad web server: CPU only, for amd64 and arm64, without models, index or law data.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Where the mounted law data, index and models are found.
ENV LAWS_DATA_DIR=/data/laws \
    STOPPED_LAWS_PATH=/data/stopped_laws.json \
    INDEX_DIR=/data/index \
    EMBEDDING_MODEL_PATH=/models/bge-m3 \
    RERANKER_MODEL_PATH=/models/bge-reranker-v2-m3

# Full precision: on a CPU, half precision was much slower.
ENV EMBEDDING_HALF_PRECISION=false \
    RERANKER_HALF_PRECISION=false

WORKDIR /app
RUN useradd --create-home --uid 10001 sanad

# The libraries of pyproject.toml, with the CPU build of torch installed first so the CUDA one is never pulled.
COPY pyproject.toml .
RUN python -c "import tomllib; libraries = tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']; print('\n'.join(name for name in libraries if name != 'pytest'))" > /tmp/requirements.txt \
    && pip install "$(grep '^torch==' /tmp/requirements.txt)" --index-url https://download.pytorch.org/whl/cpu \
    && pip install -r /tmp/requirements.txt

COPY agent ./agent
COPY api ./api
COPY config ./config
COPY database ./database
COPY guardrails ./guardrails
COPY ingestion ./ingestion
COPY model ./model
COPY monitoring ./monitoring
COPY retrieval ./retrieval
COPY ui/pages ./ui/pages
COPY ui/assets ./ui/assets

USER sanad
EXPOSE 8000

# One process only: the local index can be opened by one program. The flags keep visitor addresses out of the logs.
CMD ["uvicorn", "api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log"]
