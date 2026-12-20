# TradeBook

All your portfolios in one place, whichever brokers you use: positions, live profit and dividends. Multi-user, email + password sign-in. See `SPEC.md` for the full plan.

## Layout

- `backend/`: Python API, portfolio logic, database migrations and tests
- `frontend/`: React website
- `Dockerfile`: builds both into one app, so they share one web address

## Run it (Docker)

1. `cp .env.example .env` and fill it in (a random session secret, a DB password). Use `PT_HTTPS_ONLY=0` only for `http://localhost`.
2. `docker compose --profile app up -d --build`
3. Open http://localhost:8000 and create an account.

Migrations run automatically on start.

`PT_REDIS_URL` is optional: it shares cached prices, charts and news between restarts. Without it, the app caches in its own memory.

"Upload screenshot" sends the picture to Google's Gemini, which hands back trades and holdings for the user to check. The prompt and the models are in `backend/src/portfolio_tracker/prompt.yml`. Users can enter their own Gemini key: it stays in their browser, is passed on with each upload, and is never saved or logged by the server. `GEMINI_API_KEY` is optional: it is used for anyone who has not entered their own, up to `MAX_READS_PER_USER` and `MAX_READS_PER_SITE` a day (in `api.py`). Use a key on a paid plan for that: on the free plan Google's staff may read what is sent.

`LOGO_API_KEY` is optional: it shows company logos from Logo.dev. Use the publishable key (`pk_...`), because browsers can see it.

`TELEGRAM_KEY` is optional: it turns on the read-only Telegram bot, which users connect in Profile, Settings, Telegram. On Render, Telegram calls the site; on your computer, the app asks Telegram instead. One bot can only do one of these, so make a second bot for local use.

## Develop

```
docker compose up -d                       # Postgres on localhost:5433, Redis on localhost:6380
cd backend
uv run alembic upgrade head
PT_DATABASE_URL=postgresql+psycopg://pt:pt@localhost:5433/pt PT_SESSION_SECRET=dev PT_HTTPS_ONLY=0 \
  PT_REDIS_URL=redis://localhost:6380 uv run uvicorn portfolio_tracker.api:create_app --factory --reload
# in a second terminal, from the project folder:
cd frontend && npm install && npm run dev       # http://localhost:5173
```

Checks, from `backend/`: `uv run ruff check . && uv run mypy src && uv run pytest --cov` (integration tests need Docker running).

## Admin

Anyone can sign up (at most 30 attempts an hour across the site). Emails are not verified. To make an account an admin, run this
on the database (there is no way to do it through the app):

```sql
UPDATE users SET is_admin = true WHERE email = 'you@example.com';
```

Admins can reset passwords. They can't see other users' trades.

## Deploying for other people

- Put it behind HTTPS (e.g. Caddy or a cloud load balancer) and keep `PT_HTTPS_ONLY=1`.
- Never expose Postgres to the internet; back it up nightly.
- Store `.env` values in your host's secret manager, not in the repo.
