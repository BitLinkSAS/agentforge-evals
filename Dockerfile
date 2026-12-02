# agentforge-evals: API (uvicorn eval_ma.api:app) y worker (eval-worker) en la misma imagen.
# Instalación editable a propósito: eval_ma.bundles valida contra contracts/schemas/,
# que viaja en la imagen junto al código y no dentro de site-packages.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md NOTICE ./
COPY LICENSES ./LICENSES
COPY src ./src
COPY contracts ./contracts
RUN pip install -e . \
    && useradd --system --uid 10017 --home-dir /app evals \
    && mkdir -p /data && chown evals /data

USER evals
VOLUME ["/data"]
EXPOSE 8017
ENV EVAL_DB=/data/evals.sqlite3 \
    EVALS_JOURNAL_DIR=/data/regresiones
CMD ["uvicorn", "eval_ma.api:app", "--host", "0.0.0.0", "--port", "8017"]
