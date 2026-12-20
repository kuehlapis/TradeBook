# 1) Build the React app
FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2) Python app that serves the API and the built frontend
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/src/ src/
COPY backend/migrations/ migrations/
COPY backend/alembic.ini ./
RUN uv sync --locked --no-dev
COPY --from=web /web/dist /app/frontend/dist
RUN useradd --create-home app
USER app
EXPOSE 8000
# Migrate on start, then serve. --proxy-headers: trust X-Forwarded-Proto from the HTTPS proxy in front.
CMD ["sh", "-c", "uv run --no-sync alembic upgrade head && uv run --no-sync uvicorn portfolio_tracker.api:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers"]
