# Load tests

[k6](https://k6.io) acts as many users of a throwaway copy of TradeBook. The copy is the same Docker image Render runs, with its own Postgres and Redis. Its network has no internet, so it can't reach the live site or Yahoo; only the two functions that call Yahoo are replaced (`server.py`).

## Run it

Needs Docker. From this folder:

```
docker compose up -d --build --wait app             # start the copy, with 501 users and 35,000 trades
docker compose run --rm -e PROFILE=smoke k6         # or load, stress, history
docker compose down -v                              # delete it all
```

Run one test at a time. Each writes graphs to `results/report.html`, replacing the last ones. On GitHub: Actions → Load test → Run workflow. It also runs every Monday, with 100 users.

| Profile | Question | Fails when |
|---|---|---|
| `smoke` | Does it work? Includes one trade sent 50 times at once | Any check fails |
| `load` | Is it quick for people using it normally? Each opens their portfolio about every 10 seconds, and 1 time in 10 also logs a trade. Set how many with `-e USERS=200` | p95 is 500 ms or more, or 1% of checks fail |
| `stress` | Where does it stop keeping up? 20 to 100 portfolio loads started each second | Never: read each step |
| `history` | How slow is it with 10,000 trades? | Any check fails |

p95: 95% of replies were at least this fast.

## Results

25 December 2026, i5-13500H laptop, Docker Desktop, one app process, 45 seconds each, one run of each. k6 shared the laptop with the app. The stand-in for Yahoo takes 0.3 seconds per answer.

| Users | Portfolio p95 | Under 500 ms? | Failed requests |
|---|---|---|---|
| 200 | 122 ms | Yes | 0 |
| 300 | 1.0 s | No | 0 |
| 500 | 7.5 s | No | 0 |

These are after a fix this test led to: `history.py` asked Redis about each stock separately, and now asks once for all of them. Before it, 500 users got a p95 of 23.6 s.

The same trade sent 50 times at once was saved once, in every try.

## Test on real hosting

The numbers above are for a laptop. For a figure closer to the live site, `render.yaml` here sets up a separate copy on Render's free plan, with made-up prices and accounts. It has no Redis, because Render allows one free one and the live site uses it.

1. In Neon, create a **new, empty project** in Singapore. Don't branch the live one: a branch copies real accounts and trades.
2. In Render: New → Blueprint, choose this repository, and set **Blueprint Path** to `load-tests/render.yaml`.
3. Enter the new project's address as `PT_DATABASE_URL`, starting `postgresql+psycopg://`, and any new password as `LOAD_PASSWORD`.
4. When it is live, open `https://<its address>/api/health`. A sleeping free service takes about a minute to wake.
5. From this folder, start with 5 users, then try 10, 20 and 50, and stop when p95 passes 500 ms:

```
docker run --rm -v "${PWD}:/load:ro" grafana/k6:2.4.0 run -e PROFILE=load -e USERS=5 -e SITE=https://<its address> -e LOAD_PASSWORD=<the password> /load/test.js
```

6. Delete the Render service and the Neon project afterwards. The copy uses the same 750 free hours a month as the live site, and if they run out Render stops both.

To send the users from Grafana's servers in Singapore instead, install k6, run `k6 cloud login`, then use `k6 cloud run` with the same `-e` settings and `test.js`.

Render's rules forbid "an unreasonable or disproportionately large load" and don't mention load tests, so keep it small or ask their support first.

## Limits

- Only the portfolio page and trade logging are tested: not charts, news, uploads, live prices or the Azure function.
- The made-up users behave alike. Real ones don't.
