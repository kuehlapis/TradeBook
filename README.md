# TradeBook

[![CI](https://github.com/kuehlapis/portfolio-tracker/actions/workflows/ci.yml/badge.svg)](https://github.com/kuehlapis/portfolio-tracker/actions/workflows/ci.yml)
[![Live site](https://img.shields.io/badge/live-onrender.com-46E3B7?logo=render&logoColor=white)](https://portfolio-tracker-oy4c.onrender.com)
![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2-D71F00?logo=sqlalchemy&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-4169E1?logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-cache-DC382D?logo=redis&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![Vite](https://img.shields.io/badge/Vite-646CFF?logo=vite&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![Gemini](https://img.shields.io/badge/Google_Gemini-8E75B2?logo=googlegemini&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram_bot-26A5E4?logo=telegram&logoColor=white)
![Checked with mypy](https://img.shields.io/badge/mypy-checked-2A6DB2)
![Ruff](https://img.shields.io/badge/code_style-ruff-D7FF64?logo=ruff&logoColor=black)

**All your portfolios in one place.** TradeBook brings together the trades you make with different brokers, in US dollars and Singapore dollars, and shows them side by side: what you hold, what it's worth right now, your profit and your dividends.

Live site: https://portfolio-tracker-oy4c.onrender.com

## What it does

- **Portfolio:** your holdings for each broker, with live prices, profit for the day and overall, and fees. Everything is added up in USD or SGD, at the latest exchange rate.
- **Trades in three ways:** type them in, add a holding at its average cost, or upload screenshots or PDFs from your broker. Google's Gemini reads them, and you check every line before it's saved. Duplicate trades are spotted.
- **History you can trust:** trades are never overwritten. A correction or deletion is saved as a new record, so the past can always be replayed.
- **Dividends:** received and expected, with an estimate of the next one.
- **Markets:** a watchlist with small charts, the market mood from the VIX, and search that copes with typos.
- **Charts:** candles, moving averages, drawing tools and earnings dates on every stock.
- **Live prices:** pushed to the page over a WebSocket as they change.
- **News and discussion:** headlines about your stocks, Bluesky posts, and links to Stocktwits and Reddit.
- **Journal:** save a picture of a chart with a note, linked to one of your trades.
- **Telegram bot:** `/portfolio`, `/price`, `/dividends`, `/events` and `/news`, with buttons to pick, search for or add a company, from your phone. It can't change your trades. Send `/upload`, then a screenshot or PDF of your trades, and it answers with a link to check and save them on the website (needs the Azure Function).
- **Profit calendar:** each day's profit at a glance, and how each company did that day.
- **Performance chart:** profit or value of the whole portfolio over time, in USD or SGD.
- **Market notices:** stock market holidays, and important US economic news from ForexFactory.
- **Company logos** from Logo.dev.

## How it's built

| Part | Technology |
|---|---|
| Website | React 19, TypeScript, Vite, Lightweight Charts |
| Server | Python 3.12+, FastAPI, SQLAlchemy 2, Alembic |
| Database | PostgreSQL (Neon), with `pg_trgm` for typo search |
| Cache | Redis, for prices, charts and news |
| Market data | Yahoo Finance through `yfinance`, including its live price stream |
| Screenshot and PDF reading | Google Gemini |
| Hosting | Docker on Render (free plan) |
| Checks | pytest, Hypothesis, ruff, mypy and GitHub Actions |

The website and the server are built into one app, so they share one web address.

- `backend/`: the API, the portfolio maths, database migrations and tests
- `frontend/`: the React website
- `Dockerfile`: builds both into one app

## Run it on your computer (Docker)

1. `cp .env.example .env` and fill it in: a random session secret and a database password. Use `PT_HTTPS_ONLY=0` only for `http://localhost`.
2. `docker compose --profile app up -d --build`
3. Open http://localhost:8000 and create an account.

Database migrations run automatically when the app starts.

## Settings

| Setting | Needed? | What it's for |
|---|---|---|
| `PT_SESSION_SECRET` | Yes | Signs the sign-in cookie. Use a long random value |
| `PT_DATABASE_URL` / `PT_DB_PASSWORD` | Yes | The Postgres database |
| `PT_HTTPS_ONLY` | Yes | `1` on the live site, so the cookie is sent only over HTTPS |
| `PT_REDIS_URL` | No | Shares cached prices, charts and news between restarts. Without it, the app caches in its own memory |
| `GEMINI_API_KEY` | No | Reads screenshots and PDFs, up to a daily limit. Without it, upload is off. Use a paid-plan key: on the free plan Google's staff may read what is sent |
| `PT_AZURE_FUNCTION_URL` / `PT_AZURE_FUNCTION_KEY` | No | Reads screenshots and PDFs in the background with an [Azure Function](https://github.com/kuehlapis/azure-practice). The URL ends in `/api`. Needs `GEMINI_API_KEY` too. Without them, the app reads them itself |
| `LOGO_API_KEY` | No | Company logos. Use Logo.dev's publishable key (`pk_...`), because browsers can see it |
| `TELEGRAM_KEY` | No | Turns on the Telegram bot. Use a different bot on your computer from the one on the live site |

The prompt and the models for reading screenshots and PDFs are in `backend/src/portfolio_tracker/prompt.yml`.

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

Checks, from `backend/`: `uv run ruff check . && uv run mypy src && uv run pytest --cov`. The integration tests need Docker running.

Load tests with k6, and their results: [load-tests](load-tests/README.md).

## Security

- Passwords are hashed, and sign-in is a signed cookie that page code can't read. Changing your password signs out every device and disconnects Telegram.
- Every query is limited to the signed-in person's own data.
- A Content Security Policy lets the browser run only the site's own code.
- Keep Postgres off the public internet, back it up, and keep secrets in your host's secret store, never in the repository.

## Data

Market data comes from Yahoo Finance, which has no official free feed and isn't licensed for commercial use. Prices may be delayed, and nothing on the site is financial advice.
