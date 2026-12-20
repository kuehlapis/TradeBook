# Portfolio Tracker

Log trades, see positions and live P&L. Multi-user, email + password sign-in. See `SPEC.md` for the full plan.

## Layout

- `backend/`: Python API, portfolio logic, database migrations and tests
- `frontend/`: React website
- `Dockerfile`: builds both into one app, so they share one web address

## Run it (Docker)

1. `cp .env.example .env` and fill it in (a random session secret, a DB password). Use `PT_HTTPS_ONLY=0` only for `http://localhost`.
2. `docker compose --profile app up -d --build`
3. Open http://localhost:8000 and create an account.

Migrations run automatically on start.

## Develop

```
docker compose up -d                       # Postgres only, on localhost:5433
cd backend
uv run alembic upgrade head
PT_DATABASE_URL=postgresql+psycopg://pt:pt@localhost:5433/pt PT_SESSION_SECRET=dev PT_HTTPS_ONLY=0 \
  uv run uvicorn portfolio_tracker.api:create_app --factory --reload
# in a second terminal, from the project folder:
cd frontend && npm install && npm run dev       # http://localhost:5173
```

Checks, from `backend/`: `uv run ruff check . && uv run mypy src && uv run pytest --cov` (integration tests need Docker running).

## Admin

The first account on a new database needs no invite code; everyone after that does. To make an account an admin, run this
on the database (there is no way to do it through the app):

```sql
UPDATE users SET is_admin = true WHERE email = 'you@example.com';
```

Admins can create invite codes and reset passwords. They can't see other users' trades.

## Deploying for other people

- Put it behind HTTPS (e.g. Caddy or a cloud load balancer) and keep `PT_HTTPS_ONLY=1`.
- Never expose Postgres to the internet; back it up nightly.
- Store `.env` values in your host's secret manager, not in the repo.
