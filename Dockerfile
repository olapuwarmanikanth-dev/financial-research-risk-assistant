# Single image: the React app is built in the first stage and served by the FastAPI app.
# Images come from the AWS mirror of the official Docker library images (same images, no Docker Hub rate limits).
# On start the container migrates the schema, runs the offline demo once (synthetic sample data,
# three backtests, robustness checks), then serves on :8000. No network access is needed at runtime.
FROM public.ecr.aws/docker/library/node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts
COPY frontend/ ./
RUN npm run build

FROM public.ecr.aws/docker/library/python:3.12-slim
ARG GIT_SHA=""
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    GIT_SHA=${GIT_SHA}
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/requirements.lock ./
COPY backend/finrisk ./finrisk
# Editable install: the package finds sql/ next to itself and data/sample in /srv/data.
RUN pip install -c requirements.lock -e .
COPY backend/sql ./sql
COPY backend/docker-entrypoint.sh ./
COPY data/sample /srv/data/sample
COPY --from=web /web/dist /srv/web
RUN chmod 0755 docker-entrypoint.sh \
 && useradd --create-home --uid 10001 appuser
USER appuser
ENV WEB_DIST_DIR=/srv/web \
    LLM_PROVIDER=none \
    PORT=8000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ.get('PORT', '8000'))"
ENTRYPOINT ["./docker-entrypoint.sh"]
