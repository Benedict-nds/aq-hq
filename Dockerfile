FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONPATH=/app/backend
RUN apt-get update && apt-get install -y --no-install-recommends nginx ca-certificates && rm -rf /var/lib/apt/lists/* && useradd --create-home aq
WORKDIR /app/backend
COPY backend/requirements.runtime.lock.txt ./
RUN pip install --no-cache-dir -r requirements.runtime.lock.txt && pip check
COPY backend/app/ ./app/
COPY backend/migrations/ ./migrations/
COPY backend/alembic.ini ./
COPY deploy/ /app/deploy/
COPY scripts/migrate_sqlite.py /app/scripts/migrate_sqlite.py
COPY --from=frontend /build/dist/ /app/frontend/
RUN chown -R aq:aq /app
USER aq
EXPOSE 10000
STOPSIGNAL SIGTERM
CMD ["python", "/app/deploy/start.py"]
