# Durable EMR reconciler on Nasiko (T-09). Built by Nasiko from the upload zip made by
# scripts/build_nasiko_zip.py, which puts this file at the zip root. No secrets in the image:
# DAPR_API_TOKEN (and an OpenAI key, if not using Nasiko's LLM router) are Nasiko secrets.
FROM python:3.12-slim

RUN pip install --no-cache-dir uv==0.13.8
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY scripts ./scripts
COPY nasiko ./nasiko

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    MODEL=gpt-4o-mini \
    PRICE_IN_PER_MTOK=0.15 \
    PRICE_OUT_PER_MTOK=0.60 \
    LLM_SLOW_CALL=0 \
    LLM_SLOW_SECONDS=20

EXPOSE 8000
CMD ["sh", "nasiko/entrypoint.sh"]
