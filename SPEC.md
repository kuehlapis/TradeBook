
Portfolio Tracker (market sentiment and trading): Architecture and Build Plan
Prepared 19 Nov 2026. A deployed, personal platform: log your trades, track your portfolio and P&L, and get a constantly updated read on market and online sentiment for the companies you hold, with AI agents that brief you and answer questions. Python first.

1. What it does (user view)
   Trade journal: log trades by form or broker CSV import (buy/sell, qty, price, fees, currency, account), with strategy tags, notes and a "why I took it" field.
   Portfolio and P&L: live positions, average cost, realised and unrealised P&L, fees and dividends, SGD and USD with FX, daily portfolio value, returns vs a benchmark (SPY, STI), drawdown, Sharpe, win rate per strategy tag.
   Live prices: dashboard updates in real time over WebSockets.
   Sentiment per holding: news, filings and online discussion for each ticker you hold, scored and trended over time, with mention-volume spikes flagged.
   AI agents: a morning briefing on what changed for your holdings, a research chat ("why did NVDA sentiment drop today?") that cites its sources, and a journal coach that reviews your trades for patterns. Agents are read-only: they never place trades.
   Alerts: price moves, sentiment shifts and unusual mention spikes, sent by Telegram or email.
2. Architecture
   Broker CSV / form ──► Journal API (FastAPI) ──► Postgres (trades) + Parquet lake (DuckDB, Polars)
   ▲
   Price feeds (WebSocket/REST) ─► ingest workers ─► Kafka/Redpanda ─► consumers ─► Postgres, Redis cache
   News, filings, Reddit, HN    ─► ingest workers ─┘                  ├► NLP service (NER + FinBERT + LLM) ─► sentiment tables, pgvector
   └► alert service ─► Telegram / email
   React/TS dashboard ◄─ WebSocket push + REST ◄─ API gateway (nginx, TLS, auth)
   Agents (own loop, then LangGraph) ◄─► MCP server (read-only tools over the data)
   Prometheus + Grafana + OpenTelemetry + Langfuse across everything
3. Components
   3.1 Portfolio engine (core, build first)

Positions from trade events with FIFO lots and average cost; handles partial sells, position flips, splits and dividends. (This is where the OMS average-price bug gets done right.)
Realised/unrealised P&L, fees, multi-currency with daily FX, daily NAV snapshots, time-weighted return, benchmark comparison, max drawdown, Sharpe.
Money as Decimal, never floats. Every trade stored as an immutable event; edits are correcting events (audit trail).
3.2 Market data and networking

Prices: Finnhub (REST + WebSocket, free tier), Yahoo Finance, Alpha Vantage (the same APIs you used at Innovus). Optional crypto via Binance WebSocket.
asyncio workers with reconnect and exponential backoff, heartbeat checks, rate limiting per API, caching in Redis.
Server-to-browser WebSocket push for live prices and alerts. nginx reverse proxy, TLS (Let's Encrypt), JWT auth.
3.3 Sentiment pipeline

Sources: company news (Finnhub, RSS), SEC EDGAR filings (8-K, 10-Q), Reddit (official API, e.g. r/stocks, r/investing, r/wallstreetbets), Hacker News API. Check each source's terms and rate limits. X/Twitter's API is paid, so leave it out unless you want to pay.
Entity linking: map posts to tickers with NER plus a ticker/company alias table (builds on your HTX RoBERTa NER work).
Scoring: FinBERT as a fast baseline on every item; an LLM only for summaries and nuanced cases to control cost. Evaluate both on a labelled set (e.g. Financial PhraseBank plus 200 posts you label).
Aggregation: per-ticker sentiment and mention volume over time; spike and shift detection (z-score or similar) feeding alerts. Deduplicate reposts.
Store article and post embeddings in pgvector for the research agent.
3.4 Agentic AI (core feature)

Your own agent loop first (tool calling, step limits, retries, Pydantic outputs), then rebuilt in LangGraph; compare in the README.
MCP server with read-only tools: get_positions, get_pnl, get_prices, search_news, get_sentiment_series, get_filings, get_trades. Usable from Claude Code too.
Agents:
Morning briefing: for each holding, what moved, why (cited news/posts), sentiment change, upcoming earnings.
Research chat: answers questions with citations, using hybrid search (reuse your Doc Q&A approach: BM25 + vectors + reranking).
Journal coach: reviews recent trades against your notes and stats ("you cut winners early on momentum trades").
Alert triage: decides whether a spike is noise or news and writes the alert text.
Governance and safety: read-only tools, no trading API at all; every claim needs a source link (grounding checks); social posts and news are untrusted input, so prompt-injection defence is essential (a post saying "ignore your instructions" must not change behaviour); cost cap per day; all agent runs logged.
Evals in CI: 50+ cases covering citation accuracy, P&L questions answered from tools not memory, ticker linking, refusal to give buy/sell orders, and injection attempts.
3.5 Testing

Unit: P&L engine with hand-worked examples; property tests (Hypothesis): realised + unrealised = total change in value net of fees, FIFO lots never go negative.
Integration: Postgres, Kafka and Redis via Testcontainers; recorded API responses (VCR) so tests never call real APIs.
Contract tests for the REST API; Playwright end-to-end test for "log a trade, see P&L update"; Locust load test on the WebSocket and API; agent evals.
GitHub Actions: lint, type check (mypy), tests, coverage gate, Docker build.
3.6 Observability

Prometheus metrics: ingest messages/sec, feed lag, reconnects, API errors and rate-limit hits, consumer lag, NLP throughput, LLM cost and latency per agent.
Grafana dashboards and alert rules (feed down, lag above threshold, daily LLM cost cap). Structured JSON logs; OpenTelemetry traces; Langfuse for agent traces.
3.7 Deployment

Docker Compose for local; deploy to a GCP VM (or Cloud Run for the API) with GitHub Actions CI/CD. Optional Terraform for the infrastructure (useful for Blackstone-type roles).
Secrets in the cloud secret manager, nightly Postgres backups, a health-check endpoint and an uptime monitor.
4. Milestones (about 7 weeks; sections 9 and 10 add data and microservices work)
Week	Deliverable
1	Repo, CI, trade journal API, portfolio/P&L engine with full tests
2	Price ingestion (REST + WebSocket), Redis cache, React dashboard with live P&L
3	News/filings/Reddit/HN ingestion through Kafka, NER ticker linking, FinBERT scoring, sentiment charts
4	MCP server, own agent loop, morning briefing and research chat with citations
5	LangGraph rebuild, journal coach, alert triage, guardrails, eval suite in CI
6	Prometheus/Grafana/OTel/Langfuse, alerts, load test, deploy to GCP with TLS and auth
7	Hardening, backups, README with architecture diagram and measured results
5. Results to measure (for the resume)
Ingest throughput (messages/sec) and end-to-end feed latency (p50/p99)
Sentiment model accuracy/F1 on your labelled set (FinBERT vs LLM), and cost per 1,000 items
Alert precision (share of alerts that were real news)
Agent eval pass rate, citation accuracy, injection attacks blocked, cost and latency per briefing
Test count and coverage; uptime over the deployed period
6. Gaps this closes (from your 21 tracked jobs)
Automated tests (11 jobs), cloud (10), agentic AI (9), observability (6), Kafka/event-driven (5), WebSocket/real-time (3), trading/fintech domain (Tower, Schonfeld, quant dev, Coinbase, Blackstone, Citi, SGX, Franklin Templeton). It also reuses your real strengths: Innovus market-data APIs, HTX scraping + NER + anomaly detection, Doc Q&A hybrid search and guardrails.

7. Notes
   Personal tool, not financial advice; agents must not recommend buying or selling.
   Respect each data source's terms; keep scraping to official APIs and RSS.
   Never connect a broker trading API. Import broker CSVs only.
   8a. Build decisions (build thread, 19 Nov 2026)
   Repo: kuehlapis/portfolio-tracker (public), package portfolio_tracker (imported as pt), env vars prefixed PT_. yaosheng builds it from scratch following the guided walkthrough. Real trades never go in the repo: it ships with a synthetic demo portfolio, and real data lives only in the deployed database.
   Stack pinned: Python 3.12, FastAPI, SQLAlchemy 2 + Alembic, Postgres 16 for trades, Parquet + DuckDB + Polars for market and text data, Redpanda (Kafka API, lighter than Kafka), Redis, React + TypeScript + Vite, uv for packaging, ruff + mypy + pytest + Hypothesis.
   Week 1 starts without any API keys: the journal API and P&L engine need no external data, so they are built and tested first.
   Hosting size: Postgres + Redpanda + Redis + FinBERT + Grafana needs about 4 GB RAM, so the GCP free e2-micro (1 GB) won't fit. Use the GCP free trial credit on an e2-medium, or run FinBERT as a batch job to fit a smaller VM.
   Open questions for yaosheng: which markets they hold (Finnhub free tier is mainly US; SGX tickers need Yahoo Finance), which broker CSV to import first, and which LLM provider/key for the agents.
   8b. Step by step, and why each decision
   Week	Step	Key decisions	Why
   1	Portfolio engine + trade journal, with tests first	Trades stored as immutable events; FIFO lots; Decimal money; Postgres; pytest + Hypothesis from day one	Everything else (P&L, agents, alerts) depends on correct positions, so it must be right first. Events give an audit trail and let you rebuild positions. Decimal avoids rounding errors. Testing first fixes your biggest resume gap and avoids repeating the OMS average-price bug.
   2	Live prices + dashboard	asyncio workers; Finnhub WebSocket with REST fallback; Redis cache; server WebSocket push to React	Prices change constantly, so polling wastes API quota and is slow; WebSockets push only changes. asyncio handles many connections cheaply in one process. Redis keeps the last price so the dashboard and agents don't hit the API. Reusing Innovus APIs means you already know their quirks.
   3	News/social ingestion + sentiment	Kafka API (Redpanda); one topic per source type; NER ticker linking; FinBERT for every item, LLM only for summaries	A queue decouples slow producers (APIs with rate limits) from slower consumers (NLP), so a spike in posts doesn't crash anything and you can replay data after a bug. Redpanda is lighter than Kafka on a small VM with the same API. FinBERT is free and fast for bulk scoring; the LLM is expensive, so it's used only where judgement is needed. NER builds on your HTX work.
   4	MCP server + own agent loop + briefing and research chat	Read-only tools; agent loop written by hand first; citations required; hybrid search over pgvector	Read-only means an agent can never lose you money. Writing the loop yourself teaches tool calling, retries and step limits, which is what interviewers probe. MCP makes the tools reusable by any client (including Claude Code). Citations and hybrid search reuse your Doc Q&A grounding work and stop hallucinated "news". pgvector keeps vectors inside Postgres, so there's one less database to run.
   5	LangGraph rebuild, journal coach, alert triage, guardrails, evals	LangGraph for multi-step agents; prompt-injection defence; 50+ eval cases in CI	LangGraph is what most job descriptions name, and comparing it with your own loop gives you a strong interview story. Social posts are untrusted text, so injection defence is a real need, not a checkbox. Evals in CI catch regressions when you change a prompt or model, the same way unit tests do for code.
   6	Observability, alerts, load test, deploy	Prometheus + Grafana; OpenTelemetry + Langfuse; Locust; Docker on a GCP VM with GitHub Actions CI/CD, TLS and auth	You can't run a 24/7 system you can't see: metrics show feed lag, errors and LLM cost before you notice by accident. Langfuse shows each agent step and its cost. The load test gives real latency and throughput numbers for the resume. A single VM is cheap and simple; Docker keeps it portable to Cloud Run or Kubernetes later. TLS and auth because it holds your portfolio data.
   7	Hardening and write-up	Backups, health checks, uptime monitor, README with architecture diagram and measured results	Backups protect your trade history. Uptime and measured numbers are what make the project credible on a resume and in interviews. The README is what recruiters actually read.
   Cross-cutting choices

Python + FastAPI: your strongest language and stack; fast to build, async-friendly, and named in many of your target JDs.
Postgres for trades, Parquet + DuckDB + Polars for everything big: Postgres keeps the trade journal transactional; time series and text live in Parquet, queried with DuckDB and transformed with Polars (section 9).
React/TypeScript: you already know it from Doc Q&A and Tenant Rights, so frontend time goes to features, not learning.
Official APIs and RSS only: respects terms of service and avoids scrapers that break or get blocked.
No broker trading API: removes the only way the system could place a real trade by mistake.
Order of weeks: correctness first (P&L), then data, then intelligence (agents), then operations. Each week ends with something working and demo-able.
9. Big data layer (added 19 Nov 2026 at yaosheng's request: "deal with a lot of data")
Goal: move from "my holdings only" to a market-wide dataset in the hundreds of millions to billions of rows, so the project shows real data-engineering skills (Spark/Flink/Iceberg for Tencent; Airflow/dbt/Snowflake-style warehousing for Blackstone; Polars and tick data for quant; Ray/GPU inference for Airwallex).

9.1 Bigger, free datasets

Dataset	Size / rate	Use
Binance public market data (data.binance.vision)	Daily tick trades and order-book data per pair; easily billions of rows	Tick-level price/volume analytics, realised volatility, backtests
GDELT 2.0 events and GKG	Global news, updated every 15 minutes; very large history (also on BigQuery; export slices to Parquet)	Market-wide news volume and tone by company and country
SEC EDGAR bulk (full-text search, XBRL financials, daily index)	Every US filing	Filings sentiment, fundamentals joins
Hacker News (official API; BigQuery public dataset for history)	Tens of millions of items	Tech-stock discussion history
Common Crawl CC-NEWS	Very large news crawl	Historical news backfill (sample it; it's huge)
Reddit	Official API only, within its terms	Live discussion; no unofficial bulk dumps
All US tickers daily prices (yfinance / Alpha Vantage)	Thousands of tickers, years of history	Market-wide sentiment vs return studies
9.2 Core data stack: Parquet + DuckDB + Polars (yaosheng's choice, 19 Nov 2026)

Storage: Parquet files as the system of record for all market and text data, partitioned Hive-style by source/date/symbol, zstd-compressed, written in batches by the Redpanda consumers. Local disk on the VM first, GCS when it outgrows the disk (same layout, so no code change).
Query: DuckDB for SQL straight over the Parquet files (partition pruning, predicate pushdown into Parquet row groups). It also serves the dashboard's history queries and the agents' read-only tools. dbt-duckdb builds modelled tables (raw, staging, marts: fact_prices, fact_mentions, fact_trades, dim_ticker, dim_source) with dbt tests.
Transforms: Polars (lazy API) for the heavy jobs: tick to OHLCV bars, realised volatility, per-ticker sentiment and mention-volume windows, spike detection, feature tables for the sentiment vs return study.
Postgres stays for what must be transactional: trades, corporate actions, prices cache, users. It is not used for bulk ticks or posts.
Streaming: Redpanda topics partitioned by ticker; consumer groups; small consumers compute live windows (mentions per ticker per 5 minutes) in Polars micro-batches and flush Parquet every N seconds or M rows.
Orchestration: Dagster for daily ingestion, backfills, compaction of small Parquet files, dbt runs and model scoring, with retries and freshness checks.
Data quality: dbt tests plus checks in Dagster (uniqueness, nulls, freshness, row-count anomalies, schema drift) with alerts.
NLP at volume: batched FinBERT over Parquet partitions, dedupe (MinHash or simhash) first; LLM only on the filtered set.
Optional extensions, only if a target role asks: Iceberg tables over the same Parquet files, PySpark for a job that genuinely outgrows one machine, BigQuery for the public GDELT/HN datasets (query there, export the slice to Parquet), Ray for parallel scoring.
9.3 Extra milestones (about 3 weeks, making the plan about 10 weeks)

Week	Deliverable
8	Parquet lake layout and writers; Dagster jobs; idempotent, checkpointed backfill of Binance ticks and daily prices for all US tickers
9	dbt-duckdb marts and tests; GDELT/EDGAR/HN backfill; Polars bar and sentiment jobs; Polars vs DuckDB vs pandas benchmark
10	Live windowed aggregates from Redpanda into Parquet; batch FinBERT over the backlog; market-wide sentiment vs next-day return study
9.4 Results to measure (only once real)

Rows and GB stored; Parquet vs CSV size and compression ratio
Polars vs DuckDB vs pandas runtime and peak memory on the same jobs (bars from 1B ticks, sentiment windows, a join of mentions to returns)
Query latency over the full history (e.g. a 1-year 1-minute bar query in DuckDB)
Backfill throughput (rows/sec); streaming throughput and end-to-end lag p50/p99
Documents scored per hour; data quality checks passing; freshness SLA met %
Research result: correlation (or lack of it) between sentiment shifts and next-day returns, with honest caveats
9.5 Why these choices

Parquet: columnar and compressed, typically several times smaller than CSV and much faster to scan; every tool here (DuckDB, Polars, Spark, BigQuery) reads it, so nothing is locked in. It also builds directly on your SC4023 columnar database work.
DuckDB: an embedded analytical database, no server to run or pay for, fast SQL over Parquet on one machine; fits a student budget and a single VM.
Polars: multi-threaded, lazy query planning, much lower memory than pandas; the benchmark against DuckDB and pandas is a concrete interview story (quant firms use Polars for research).
One machine first: a well-tuned single node handles billions of rows with these tools; Spark and a warehouse are added only when a job measurably needs them, which is itself a good engineering answer.
9.6 Hot path and reliability

Live volume: Binance/Bybit public WebSocket trade and order-book streams for 20 to 50 crypto pairs (no key, thousands of messages a second at busy times) alongside the Finnhub equity stream, from week 2.
Recent data for the dashboard: latest bars and sentiment cached in Redis and Postgres; anything historical is read from Parquet via DuckDB.
Backfills are idempotent and checkpointed: a rerun or crash never duplicates rows (same principle as the CSV import in milestone 1). Writes go to a temp file then an atomic rename, so readers never see half a file.
Small-file compaction job so streaming writes don't leave millions of tiny Parquet files.
Portfolio engine: keeps event replay but adds periodic snapshots once trade history grows.
Hosting: budget 50 to 100 GB of disk on the VM; move cold partitions to GCS with lifecycle rules.
Scope: only what is actually built and measured goes on the resume.
10. Microservices (added 25 Nov 2026 at yaosheng's request)
Goal: real microservices practice (independent services, owned data, versioned contracts, independent deploys, resilience, tracing), not just several processes sharing one database. Kept to six services so the scope stays realistic; splitting further would add work without teaching anything new.

10.1 Services and what each owns

Service	Does	Owns (database per service)	Publishes / exposes
portfolio	Trade journal, CSV import, P&L engine (milestone 1 code)	Postgres schema portfolio	REST API; trade.logged.v1 via an outbox table
marketdata	Equity and crypto WebSocket/REST ingestion, bars	Postgres schema marketdata (latest prices) + Parquet prices/	price.tick.v1, price.bar.v1; REST for latest prices
ingest	News, filings, Reddit, HN, GDELT collectors	Parquet documents/raw/ + checkpoint table in schema ingest	document.raw.v1
nlp	Dedupe, ticker linking (NER), FinBERT scoring, sentiment windows	Schema nlp + Parquet documents/scored/	document.scored.v1, sentiment.window.v1; REST for sentiment series
alerts (Java, Spring Boot)	Spike/shift detection, triage, Telegram/email delivery	Schema alerts	alert.raised.v1; REST for alert history
agents	Briefing, research chat, journal coach; MCP server	Schema agents (runs, traces, cost)	REST/chat API; MCP tools that call the other services' APIs
No cross-service table reads. One Postgres instance keeps hosting cheap, but each service gets its own schema and its own database user with grants on that schema only, so a stray cross-schema query fails. Other services get data through events or the owner's API.
The React dashboard talks only to the gateway, never to a service directly.
10.2 Contracts

A shared libs/contracts package holds every event as a Pydantic model with event_id, event_type, schema_version, occurred_at, trace_context and a payload. Topics are named by event and major version (document.scored.v1).
Rules: adding an optional field is a minor change; removing or renaming a field means a new .v2 topic, with both published during migration. A CI check compares each model's JSON Schema with the last released one and fails on a breaking change.
Each service's OpenAPI spec is exported and committed; CI fails if the code and the committed spec differ. Callers use clients generated from those specs, and consumer contract tests replay recorded events and responses.
10.3 Independent build and deploy

Monorepo: services/<name></name>/ (own pyproject.toml, Dockerfile, tests), libs/contracts, libs/common (logging, tracing, health checks), deploy/.
One GitHub Actions workflow per service with path filters: it lints, type-checks, tests, builds and pushes only that service's image (tagged with the git SHA), then deploys only that service. A change to libs/contracts triggers every consumer's tests.
10.4 Resilience

/health (process alive) and /ready (database, broker and dependencies reachable) on every service; Docker and Kubernetes probes use them.
Outgoing calls have timeouts, retries with exponential backoff and jitter, and a circuit breaker; external APIs also have per-source rate limits.
Idempotent consumers: a processed_events table keyed by event_id per consumer, so redelivery never double-counts. Producers that also write to their database use the outbox pattern, so an event is never lost or sent for a rolled-back write.
Poison messages go to <topic></topic>.dlq after N attempts, with a small replay tool and a Grafana panel for DLQ depth.
Graceful shutdown: stop consuming, finish in-flight work, commit offsets.
Failure tests: kill a service or the broker in the Compose integration suite and assert nothing is lost or duplicated after recovery.
10.5 Distributed tracing

OpenTelemetry in every service (FastAPI, HTTP client, Kafka producer and consumer, database instrumented). Trace context travels in Kafka message headers, so one trace follows a news item from ingest through nlp to alerts and the agents' briefing.
Collector to Jaeger or Grafana Tempo; logs carry trace_id so logs and traces link. Langfuse stays for LLM-specific traces.
10.6 Gateway and Kubernetes (optional, after the core works)

Traefik (or nginx) as the API gateway: routing to services, TLS, auth (JWT) and rate limiting in one place.
Kubernetes: kind locally, with a Helm chart (one Deployment, Service, probes, resource limits and HPA per service; Redpanda and Postgres via their charts). GKE Autopilot is optional because it costs money; the VM with Docker Compose stays the default deploy.
10.7 Where it fits in the milestones

Week	Microservices work
2	Restructure into the monorepo; milestone 1 code becomes the portfolio service (own schema, /ready, committed OpenAPI spec); libs/contracts and libs/common; marketdata as the second service; per-service CI; Compose runs both plus Redpanda
3	ingest and nlp services; idempotent consumers, DLQ, outbox for trade.logged.v1; OpenTelemetry with trace context in Kafka headers
4 to 5	agents service using generated clients for the other services' APIs (never their tables); schema-compatibility check in CI
6 to 7	alerts service in Spring Boot (about one extra week); Traefik gateway with TLS and auth; Jaeger/Tempo in the deployed stack; failure-injection tests
11 (optional)	Helm chart and kind cluster in CI; GKE Autopilot only if a target role asks for Kubernetes
10.8 Results to measure (only once real)

Number of independently deployed services and per-service CI time
Events lost or duplicated in failure-injection tests (target zero) and recovery time after a service restart
End-to-end latency from a news item arriving to its alert (p50/p99), taken from the traces
DLQ rate, consumer lag, and retry counts under load
10.9 Why these choices

Six services: each maps to a real boundary (different data, scaling and failure modes: ingestion is I/O-bound, NLP is CPU-bound, the portfolio is transactional). More services would mostly add plumbing.
Schema per service on one Postgres: gives the real constraint (no shared tables, separate credentials) without paying for several databases.
Pydantic contracts in a shared package: same language everywhere, so this is simpler than Avro and a schema registry; the JSON Schema diff in CI gives the same protection against breaking changes. Avro and a registry can come later if a role asks.
Monorepo with per-service pipelines: one place to change a contract and see every consumer's tests, while each service still builds and deploys on its own.
10.10 Alerts service in Spring Boot (yaosheng's choice, 25 Nov 2026)

Java 21 + Spring Boot 3: Spring Kafka consumers for document.scored.v1, sentiment.window.v1 and price.bar.v1; Spring Data JPA on its own alerts schema with Flyway migrations; Actuator for /actuator/health (liveness and readiness) and Prometheus metrics; Micrometer tracing with OpenTelemetry so the same trace continues from the Python services.
Contracts: Java classes generated from the JSON Schemas in libs/contracts (jsonschema2pojo), so Python and Java share one source of truth; the compatibility check in CI covers both.
Same resilience rules: idempotent consumer table, retries with backoff, dead-letter topic via Spring Kafka's error handler.
Tests: JUnit 5 unit tests, Testcontainers integration tests with real Kafka (Redpanda) and Postgres, and a consumer contract test that replays recorded events from the Python producers.
Own Gradle build, Dockerfile and path-filtered CI workflow, like every other service.
Why: Spring Boot is named in several target roles (DSTA EDS, NCS, Airwallex, banks); one real Java service talking to Python services through versioned contracts shows polyglot microservices, not just Spring tutorials.
