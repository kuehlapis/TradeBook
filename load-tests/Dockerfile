# The hosted test copy (render.yaml here): the API without the website, with made-up prices and accounts. Never for real users.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY backend/src/ src/
COPY backend/migrations/ migrations/
COPY backend/alembic.ini ./
RUN uv sync --locked --no-dev
COPY load-tests/server.py load-tests/seed.py /load/
RUN useradd --create-home app
USER app
EXPOSE 8000
CMD ["sh", "-c", "uv run --no-sync alembic upgrade head && uv run --no-sync python /load/seed.py && exec uv run --no-sync uvicorn server:app --app-dir /load --host 0.0.0.0 --port 8000 --proxy-headers"]
