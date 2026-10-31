FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

# Build context is the repo root (like wi_super_root/wi_ingestion): sibling
# packages are not on PyPI, so each is copied in and installed editable in
# dependency order. The worker needs the shared Meta client and the data
# layer - not the LangGraph agent. Start command (python -m
# wi_nudges.worker) is the Railway service's own; this CMD matches it.
COPY llm_gateway /llm_gateway
RUN pip install --no-cache-dir -e /llm_gateway

COPY wi_meta /wi_meta
RUN pip install --no-cache-dir -e /wi_meta

COPY wi_data_access /wi_data_access
RUN pip install --no-cache-dir -e /wi_data_access

COPY wi_nudges /app
RUN pip install --no-cache-dir -e .

CMD ["python", "-m", "wi_nudges.worker"]
