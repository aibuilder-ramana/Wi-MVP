FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    gcc \
    g++ \
    && rm -rf /var/lib/apt/lists/*

# Sibling packages this depends on, in dependency order - none of these are
# on PyPI (this is a monorepo), so each has to be copied in and installed
# editable before the next thing that needs it.
COPY llm_gateway /llm_gateway
RUN pip install --no-cache-dir -e /llm_gateway

COPY wi_data_access /wi_data_access
RUN pip install --no-cache-dir -e /wi_data_access

COPY wi_answer_query /wi_answer_query
RUN pip install --no-cache-dir -e /wi_answer_query

COPY wi_people_recommendation /wi_people_recommendation
RUN pip install --no-cache-dir -e /wi_people_recommendation

COPY wi_demo /wi_demo
RUN pip install --no-cache-dir -e /wi_demo

COPY wi_super_root /app
RUN pip install --no-cache-dir -e .

EXPOSE 8000

CMD ["uvicorn", "wi_super_root.main:app", "--host", "0.0.0.0", "--port", "8000"]
