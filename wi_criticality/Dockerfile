FROM python:3.11-slim

WORKDIR /app

# Exact third-party versions first (see scripts/lock_deps.sh), so a rebuild
# installs the same code; Wi's own packages below are then installed with
# --no-deps and never re-resolve anything.
COPY wi_criticality/requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock

COPY llm_gateway /llm_gateway
RUN pip install --no-cache-dir --no-deps -e /llm_gateway

COPY wi_criticality /app
RUN pip install --no-cache-dir --no-deps -e .

EXPOSE 8000

# HOST=:: if the private network reaches the service over IPv6 only.
CMD ["sh", "-c", "exec uvicorn wi_criticality.main:app --host ${HOST:-0.0.0.0} --port ${PORT:-8000}"]
