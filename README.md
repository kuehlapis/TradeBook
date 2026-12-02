# Portfolio Tracker

Log trades, see positions and live P&L. Multi-user, email + password sign-in. See `SPEC.md` for the full plan.

## Run it (Docker)

1. `cp .env.example .env` and fill it in (a random session secret, a DB password). Use `PT_HTTPS_ONLY=0` only for `http://localhost`.
2. `docker compose --profile app up -d --build`
3. Open http://localhost:8000 and create an account.

Migrations run automatically on start.

## Develop

```
docker compose up -d                       # Postgres only, on localhost:5433
uv run alembic upgrade head
PT_DATABASE_URL=postgresql+psycopg://pt:pt@localhost:5433/pt PT_SESSION_SECRET=dev PT_HTTPS_ONLY=0 \
  uv run uvicorn portfolio_tracker.api:create_app --factory --reload
cd web && npm install && npm run dev       # http://localhost:5173
```

Checks: `uv run ruff check . && uv run mypy src && uv run pytest --cov` (integration tests need Docker running).

## Deploying for other people

- Put it behind HTTPS (e.g. Caddy or a cloud load balancer) and keep `PT_HTTPS_ONLY=1`.
- Never expose Postgres to the internet; back it up nightly.
- Store `.env` values in your host's secret manager, not in the repo.
