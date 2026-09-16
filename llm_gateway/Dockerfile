FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

# No sibling packages - llm_gateway is the lowest-level dependency in this
# monorepo (wi_data_access depends on it, not the other way around).
COPY llm_gateway /app
RUN pip install --no-cache-dir -e .

EXPOSE 8000

CMD ["uvicorn", "llm_gateway.main:app", "--host", "0.0.0.0", "--port", "8000"]
