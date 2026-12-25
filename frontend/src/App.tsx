import { lazy, Suspense, useCallback, useRef, useState, useSyncExternalStore } from "react";
import { DividendSources } from "./DividendSources";
import { Logo, LogoCredit } from "./Logo";
import { Telegram } from "./Telegram";
import { api, useLive, useLoad, ApiError, type Dividend, type Entry, type Portfolio as PortfolioData, type Position, type TradeRow, type User } from "./api";
import { convertDividend, convertPosition, CURRENCIES, type Currency, type Shown } from "./convert";
import { day, isOpen, money, netPnl, num, signed, tone } from "./format";
import dusk from "./assets/dusk.jpg";
import { Journal, tradeJournal } from "./Journal";
import { Home, Markets, NEWS } from "./Market";
import { MarketNotices } from "./MarketNotices";
import { OverTime } from "./OverTime";
import { FEW, ShowMore } from "./ShowMore";
import { canRead, ScreenshotImport } from "./ScreenshotImport";
import { TradeForm } from "./TradeForm";

const MarketDetail = lazy(() => import("./MarketDetail")); // the chart library loads only when a market is opened

const REFRESH_MS = 30_000;
const LIVE_MS = 10_000;


// Against what was paid. A short position's cost is negative, and free shares have none.
const openPct = (p: Position) => (p.unrealised === null || Number(p.cost) === 0 ? null : (Number(p.unrealised) / Math.abs(Number(p.cost))) * 100);

const PAGES = { "#/": "Markets", "#/portfolio": "Portfolio", "#/journal": "Journal", "#/profile": "Profile", "#/admin": "Admin" } as const;
type Page = keyof typeof PAGES;
const HISTORY = "#/portfolio/history"; // a tab of the portfolio page
const PNL = "#/portfolio/pnl"; // another
const SETTINGS = "#/profile/settings"; // a tab of the profile page. It opens on Telegram
const PASSWORD = "#/profile/settings/password";
const REVIEW = "#/review/"; // followed by the id of a file sent to the Telegram bot, which links here
const TRADE_JOURNAL = tradeJournal(""); // followed by a trade's id

function onHash(notify: () => void) {
  window.addEventListener("hashchange", notify);
  return () => window.removeEventListener("hashchange", notify);
}

// "#/market/%5EGSPC" is one market's own page, "#/stock/AAPL" one of your stocks.
function detailIn(hash: string): { symbol: string; stock: boolean } | null {
  const found = hash.match(/^#\/(market|stock)\/(.+)$/);
  try {
    return found && { symbol: decodeURIComponent(found[2]), stock: found[1] === "stock" };
  } catch {
    return null; // a mangled address
  }
}

export default function App() {
  const me = useLoad("me", () => api<User>("/me"));
  const [changed, setUser] = useState<User | null | undefined>(undefined); // by signing in or out since then
  const user = changed !== undefined ? changed : (me.data ?? (me.error ? null : undefined)); // undefined = still checking
  const hash = useSyncExternalStore(onHash, () => window.location.hash);

  const [upload, setUpload] = useState<{ ready: Promise<boolean> | null; sentId: string | null } | null>(null); // kept here, so it carries on while other pages are used
  const [uploadOpen, setUploadOpen] = useState(false);
  const [saves, setSaves] = useState(0); // counts uploads saved, so that the portfolio loads again

  const open = detailIn(hash);
  const review = hash.startsWith(REVIEW) ? hash.slice(REVIEW.length) : null;
  if (user && review && upload?.sentId !== review) { // they followed the bot's link
    setUpload({ ready: null, sentId: review });
    setUploadOpen(true);
  }
  const detail = open && (user || !open.stock) && (
    <Suspense fallback={<p className="muted" role="status">Loading…</p>}><MarketDetail key={hash} {...open} signedIn={!!user} /></Suspense>
  );

  const signOut = useCallback(() => {
    api("/auth/logout", { method: "POST" }).then(() => { setUser(null); setUpload(null); }).catch((e: Error) => window.alert(`You’re still signed in. ${e.message}`));
  }, []);

  if (user === undefined) return <main className="center muted" role="status">Loading…</main>;
  if (user === null) {
    const form = hash === "#/sign-in" || review ? "login" : hash === "#/get-started" ? "register" : null;
    return (
      <>
        <header className={detail ? "bar" : "bar over"}>
          <div className="wrap">
            <a className="brand" href="#/">TradeBook</a>
            <div className="join">
              <a className="button link" href="#/sign-in">Sign in</a>
              <a className="button" href="#/get-started">Get started</a>
            </div>
          </div>
        </header>
        {form ? (
          // key: switching between the two starts with an empty form
          <SignIn key={form} mode={form} onSignedIn={(u) => { if (!review) window.location.hash = "#/"; setUser(u); }} />
        ) : detail ? (
          <main className="wrap">{detail}</main>
        ) : (
          <Home
            intro={
              <>
                <h1>All your portfolios in one place</h1>
                <p>Bring your trades from every broker together and follow them side by side.</p>
                <a className="button" href="#/get-started">Start your tradebook</a>
              </>
            }
          />
        )}
        <LogoCredit />
      </>
    );
  }
  if (user.must_change_password)
    return (
      <main className="wrap stack">
        <h1>Choose a new password</h1>
        <p>Your password was reset. Enter the temporary one, then pick your own.</p>
        <ChangePassword onChanged={setUser} />
        <button className="link" onClick={signOut}>Sign out</button>
      </main>
    );

  const page: Page = hash in PAGES && (hash !== "#/admin" || user.is_admin) ? (hash as Page) : open?.stock || hash === HISTORY || hash === PNL || review ? "#/portfolio" : hash.startsWith(TRADE_JOURNAL) ? "#/journal" : hash.startsWith(SETTINGS) ? "#/profile" : "#/";
  const pages = (Object.keys(PAGES) as Page[]).filter((p) => p !== "#/admin" || user.is_admin);
  return (
    <>
      <header className="bar">
        <div className="wrap">
          <span className="brand">TradeBook</span>
          <nav aria-label="Main">
            {pages.map((p) => (
              <a key={p} href={p} aria-current={p === page ? (detail ? "true" : "page") : undefined}>{PAGES[p]}</a>
            ))}
          </nav>
          <span className="who muted">{user.email}</span>
          <button className="link" onClick={signOut}>Sign out</button>
        </div>
      </header>
      <main className="wrap">
        <MarketNotices />
        {detail}
        {!detail && page === "#/" && <Markets news={hash === NEWS} />}
        {!detail && page === "#/portfolio" && <Portfolio tab={hash === HISTORY || hash === PNL ? hash : "#/portfolio"} saves={saves} onExpired={signOut} onUpload={() => { if (!upload) setUpload({ ready: canRead(), sentId: null }); setUploadOpen(true); }} />}
        {page === "#/journal" && <Journal tradeId={hash.startsWith(TRADE_JOURNAL) ? decodeURIComponent(hash.slice(TRADE_JOURNAL.length)) : null} />}
        {page === "#/profile" && <Profile user={user} hash={hash} onUser={setUser} onSignOut={signOut} />}
        {page === "#/admin" && <Admin />}
      </main>
      {upload && (
        <ScreenshotImport key={upload.sentId} {...upload} open={uploadOpen} onOpen={setUploadOpen} onSaved={() => setSaves((n) => n + 1)} onClose={() => { if (review) window.location.hash = "#/portfolio"; setUpload(null); }} />
      )}
    </>
  );
}

function SignIn({ mode, onSignedIn }: { mode: "login" | "register"; onSignedIn: (u: User) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const registering = mode === "register";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      onSignedIn(await api<User>(`/auth/${mode}`, { method: "POST", body: JSON.stringify({ email, password }) }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="hero sign-in">
      <img className="photo" src={dusk} alt="" />
      <div className="scrim" />
      <div className="wrap">
      <div className="intro">
        <h1>TradeBook</h1>
        <p>All your portfolios in one place, whichever brokers you use.</p>
      </div>
      <div className="card">
      <h2>{registering ? "Create your account" : "Sign in"}</h2>
      <form onSubmit={submit} className="stack">
        <label>Email<input required type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label>
          Password{registering && " (8+ characters)"}
          <input
            required
            type="password"
            minLength={registering ? 8 : 1}
            autoComplete={registering ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <button type="submit" disabled={busy}>{busy ? "…" : registering ? "Create account" : "Sign in"}</button>
        {error && <p className="error" role="alert">{error}</p>}
      </form>
      <a className="more" href={registering ? "#/sign-in" : "#/get-started"}>
        {registering ? "Have an account? Sign in" : "New here? Create an account"}
      </a>
      </div>
      </div>
    </main>
  );
}

function ChangePassword({ onChanged }: { onChanged: (u: User) => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      onChanged(await api<User>("/auth/password", { method: "POST", body: JSON.stringify({ current, new: next }) }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="stack narrow">
      <label>Current password<input required type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} /></label>
      <label>New password (8+ characters)<input required type="password" minLength={8} autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} /></label>
      <button type="submit" disabled={busy}>{busy ? "…" : "Change password"}</button>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );
}

function Admin() {
  const [email, setEmail] = useState("");
  const [result, setResult] = useState<{ label: string; secret: string } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<{ label: string; secret: string }>) {
    setBusy(true);
    setResult(null);
    setError("");
    try {
      setResult(await action());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function reset(e: React.FormEvent) {
    e.preventDefault();
    if (!confirm(`Reset the password for ${email}? They will be signed out everywhere.`)) return;
    run(async () => {
      const r = await api<{ temporary_password: string }>("/admin/reset-password", { method: "POST", body: JSON.stringify({ email }) });
      return { label: `Temporary password for ${email}`, secret: r.temporary_password };
    });
  }

  return (
    <>
      <h1>Admin</h1>
      <section>
        <form onSubmit={reset} className="stack narrow">
          <h2>Reset a password</h2>
          <p className="muted">The user is signed out everywhere and gets a temporary password from you. Emails aren’t verified, so first make sure the request comes from the account’s owner.</p>
          <label>User’s email<input required type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
          <button type="submit" className="secondary" disabled={busy}>Reset password</button>
        </form>
      </section>
      <section role="status">
        {result && (
          <div className="secret">
            <span>{result.label}</span>
            <output>{result.secret}</output>
            <small>Copy it now. It won’t be shown again.</small>
          </div>
        )}
      </section>
      {error && <p className="error" role="alert">{error}</p>}
    </>
  );
}

function Profile({ user, hash, onUser, onSignOut }: { user: User; hash: string; onUser: (u: User) => void; onSignOut: () => void }) {
  const [changed, setChanged] = useState(false);
  const settings = hash.startsWith(SETTINGS);
  return (
    <>
      <h1>Profile</h1>
      <nav className="tabs" aria-label="Profile">
        <a href="#/profile" aria-current={settings ? undefined : "page"}>Your details</a>
        <a href={SETTINGS} aria-current={settings ? "page" : undefined}>Settings</a>
      </nav>
      {settings ? (
        <>
          <nav className="subtabs" aria-label="Settings">
            <a href={SETTINGS} aria-current={hash === PASSWORD ? undefined : "page"}>Telegram</a>
            <a href={PASSWORD} aria-current={hash === PASSWORD ? "page" : undefined}>Change password</a>
          </nav>
          {hash === PASSWORD ? (
            <section className="stack">
              <h2>Change password</h2>
              <p className="muted">This signs you out on your other devices and disconnects Telegram.</p>
              {changed ? <p role="status">Password changed.</p> : <ChangePassword onChanged={(u) => { onUser(u); setChanged(true); }} />}
            </section>
          ) : <Telegram />}
        </>
      ) : (
        <section className="stack">
          {user.name !== user.email && <p><span className="muted">Name</span><br />{user.name}</p>}
          <p><span className="muted">Email</span><br />{user.email}</p>
          <button className="secondary" onClick={onSignOut}>Sign out</button>
        </section>
      )}
    </>
  );
}

function Portfolio({ tab, saves, onExpired, onUpload }: { tab: "#/portfolio" | typeof PNL | typeof HISTORY; saves: number; onExpired: () => void; onUpload: () => void }) {
  const [logging, setLogging] = useState(false);
  const [notice, setNotice] = useState("");
  const log = () => { setLogging(true); setNotice(""); };

  // Every 30 seconds also catches trades added in another tab.
  const { data, error, reload: refresh } = useLoad(`portfolio ${saves}`, async () => {
    try {
      return { ...(await api<PortfolioData>("/portfolio")), at: new Date() };
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onExpired();
      throw e;
    }
  }, REFRESH_MS, true);
  // Live prices land in the server's cache, so a fresh /positions recomputes values; at most every 10 seconds.
  const lastLive = useRef(0);
  useLive(data?.positions.filter(isOpen).map((p) => p.symbol) ?? [], () => {
    if (Date.now() - lastLive.current < LIVE_MS) return;
    lastLive.current = Date.now();
    refresh();
  });

  const [broker, setBroker] = useState<string | null>(null); // null: all of them
  const brokers = [...new Set(data?.trades.map((t) => t.account))]; // the one used last comes first
  const here = (row: { account: string }) => broker === null || row.account === broker;
  const positions = data?.positions.filter(here) ?? [];
  const trades = data?.trades.filter(here) ?? [];
  const [chosen, setChosen] = useState<Currency>("USD");
  const rate = data?.rate ?? null;
  const traded = [...new Set(positions.map((p) => p.currency))];
  // Without a rate, amounts in one currency can still be added up. In two, there is no total to show.
  const ccy = rate ? chosen : traded.length === 1 ? traded[0] : null;
  const totals = positions.map((p) => convertPosition(p, ccy ?? p.currency, rate));
  const dividends = (data?.dividends.filter(here) ?? []).map((d) => convertDividend(d, ccy ?? d.currency, rate));
  const open = totals.filter(isOpen);

  return (
    <>
      <div className="title">
        <h1>Portfolio</h1>
        <div className="join">
          <button className="secondary" onClick={() => { onUpload(); setNotice(""); }}>Upload screenshots or PDFs</button>
          <button onClick={log}>Log trade</button>
        </div>
      </div>
      {logging && <TradeForm positions={data?.positions ?? []} brokers={brokers} onSaved={(message) => { setLogging(false); setNotice(message); refresh(); }} onClose={() => setLogging(false)} />}
      <p className="notice" role="status">{notice}</p>

      {error && (
        <section className="state" role="alert">
          <p className="error">Couldn’t load the latest figures: {error}</p>
          <button className="secondary" onClick={refresh}>Try again</button>
        </section>
      )}
      {!data && !error && <div className="skeleton" role="status" aria-label="Loading your portfolio"><span /><span /><span /><span /></div>}

      {data && data.trades.length === 0 && data.positions.length === 0 && (
        <section className="state">
          <h2>No trades yet</h2>
          <p>Log your first trade to see its value and profit here.</p>
          <button onClick={log}>Log your first trade</button>
        </section>
      )}

      {data && data.positions.length > 0 && (
        <>
          <nav className="tabs" aria-label="Portfolio">
            {([["#/portfolio", "Holdings"], [PNL, "P&L"], [HISTORY, "History"]] as const).map(([to, name]) => (
              <a key={to} href={to} aria-current={to === tab ? "page" : undefined}>{name}</a>
            ))}
          </nav>
          {brokers.length > 1 && (
            <div className="ranges brokers" role="group" aria-label="Broker">
              {[null, ...brokers].map((b) => <button key={b ?? ""} className="range" aria-pressed={b === broker} onClick={() => setBroker(b)}>{b ?? "All brokers"}</button>)}
            </div>
          )}
          {tab === HISTORY ? <History positions={positions} trades={trades} brokers={brokers} onChanged={refresh} /> : (
            <>
              {rate && (
                <div className="ranges brokers" role="group" aria-label="Show amounts in">
                  {CURRENCIES.map((c) => <button key={c} className="range" aria-pressed={c === ccy} onClick={() => setChosen(c)}>{c}</button>)}
                  <span className="muted">1 USD = {num(rate.usd_sgd)} SGD{rate.as_of && ` on ${day(rate.as_of)}, the last rate we could load`}</span>
                </div>
              )}
              {ccy && tab === PNL ? (
                <OverTime key={broker} broker={broker} trades={data.trades.length} positions={totals} ccy={ccy} rate={rate} />
              ) : ccy ? (
                <>
                  <Summary ccy={ccy} rows={totals} dividends={dividends} />
                  {broker === null && brokers.length > 1 && <Brokers positions={totals} />}
                </>
              ) : <p className="muted" role="status">Totals need the USD to SGD exchange rate, which couldn’t be loaded. Trying again every 30 seconds.</p>}
              {tab !== PNL && (
                <>
                  <section className="ledger">
                    <div className="section-head">
                      <h2>Positions</h2>
                      <span className="muted">Prices loaded at {data.at.toLocaleTimeString()}, refreshed every 30 seconds. Open a symbol for its dividends and year to date</span>
                    </div>
                    {open.length === 0 ? <p className="muted">No open positions.</p> : <PositionsTable rows={open} />}
                    <LeftOut rows={totals} />
                  </section>
                  <Dividends rows={dividends} held={open} trades={trades} />
                </>
              )}
            </>
          )}
        </>
      )}
    </>
  );
}

// Everything here is already in `ccy`.
function Summary({ ccy, rows, dividends }: { ccy: string; rows: Shown["positions"]; dividends: Shown["dividends"] }) {
  const [showing, setShowing] = useState(false);
  const sum = (rows: Position[], pick: (p: Position) => string | null) => rows.reduce((total, p) => total + Number(pick(p) ?? 0), 0);
  const priced = rows.filter((p) => p.unrealised !== null);
  const cost = priced.reduce((total, p) => total + Math.abs(Number(p.cost)), 0);
  const dated = rows.filter((p) => p.day !== null);
  const next = dividends.filter((d) => d.upcoming).at(-1); // newest first, so the last is the soonest
  const profit = (name: string, pick: (p: Position) => string | null, base = 0) => {
    const known = rows.some((p) => pick(p) !== null);
    const value = sum(rows, pick);
    return (
      <div>
        <dt>{name}</dt>
        <dd className={known ? tone(value) : ""}>{known ? signed(value) : "—"}{known && base > 0 && <small>{signed((value / base) * 100)}%</small>}</dd>
      </div>
    );
  };
  return (
    <>
      <dl className="summary">
        <div className="lead"><dt>Total value</dt><dd>{money(sum(rows, (p) => p.market_value), ccy)}</dd></div>
        {profit("Day profit", (p) => p.day, sum(dated, (p) => p.day_base))}
        {profit("Unrealised", (p) => p.unrealised, cost)}
        {profit("Year to date", (p) => p.ytd)}
        {profit("Overall profit", netPnl)}
        {profit("Realised", (p) => p.realised)}
        <div><dt>Dividends</dt><dd>{rows.some((p) => Number(p.dividends) !== 0) ? <button type="button" className="link figure" aria-haspopup="dialog" aria-label={`Dividends ${money(sum(rows, (p) => p.dividends))}, see where they come from`} onClick={() => setShowing(true)}>{money(sum(rows, (p) => p.dividends))}</button> : money(0)}</dd></div>
        <div><dt>Fees paid</dt><dd>{money(sum(rows, (p) => p.fees))}</dd></div>
        <div><dt>Next dividend{next?.guessed && " (estimate)"}</dt><dd>{next ? <>{exDate(next, false)}<small>{next.symbol}</small></> : "—"}</dd></div>
      </dl>
      {showing && <DividendSources ccy={ccy} positions={rows} dividends={dividends} onClose={() => setShowing(false)} />}
      <p className="muted">Day profit covers the latest trading day. Overall profit is realised plus unrealised plus dividends, less fees.</p>
    </>
  );
}

// Shown under the positions: these come and go with each refresh, and above the table they would push it around.
function LeftOut({ rows }: { rows: Position[] }) {
  const unpriced = rows.filter((p) => isOpen(p) && p.price === null).map((p) => p.symbol);
  const undated = rows.filter((p) => !unpriced.includes(p.symbol) && (p.day === null || p.ytd === null)).map((p) => p.symbol);
  return (
    <>
      {unpriced.length > 0 && <p className="muted">Totals leave out {unpriced.join(", ")}: no price found.</p>}
      {undated.length > 0 && <p className="muted">Day profit and year to date leave out {undated.join(", ")}: no price history found.</p>}
    </>
  );
}

function Brokers({ positions }: { positions: Position[] }) {
  const groups = new Map<string, Position[]>();
  for (const p of positions) groups.set(p.account, [...(groups.get(p.account) ?? []), p]);
  const sum = (rows: Position[], pick: (p: Position) => string | null) =>
    rows.every((p) => pick(p) === null) ? null : rows.reduce((total, p) => total + Number(pick(p) ?? 0), 0);
  return (
    <section>
      <div className="section-head"><h2>By broker</h2></div>
      <div className="scroll" tabIndex={0} role="region" aria-label="By broker">
        <table className="steady brokers-table">
          <thead>
            <tr><th>Broker</th><th className="r">Value</th><th className="r">Day profit</th><th className="r">Unrealised</th><th className="r">Year to date</th><th className="r">Overall profit</th></tr>
          </thead>
          <tbody>
            {[...groups].sort(([a], [b]) => a.localeCompare(b)).map(([key, rows]) => (
              <tr key={key}>
                <th scope="row">{rows[0].account}</th>
                <td className="r">{money(sum(rows, (p) => (isOpen(p) ? p.market_value : "0")), rows[0].currency)}</td>
                {[(p: Position) => p.day, (p: Position) => (isOpen(p) ? p.unrealised : "0"), (p: Position) => p.ytd, netPnl].map((pick, i) => {
                  const value = sum(rows, pick);
                  return <td key={i} className={`r ${tone(value)}`}>{signed(value)}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// The month a trade shows under, in the reader's own time zone: "2026-12"
const monthOf = (ts: string) => { const d = new Date(ts); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; };

function History({ positions, trades: logged, brokers, onChanged }: { positions: Position[]; trades: TradeRow[]; brokers: string[]; onChanged: () => void }) {
  const [editing, setEditing] = useState<TradeRow | null>(null);
  const [changed, setChanged] = useState("");
  const [failed, setFailed] = useState("");

  async function remove(t: TradeRow) {
    const what = `${t.side === "BUY" ? "buy" : "sell"} of ${num(t.quantity)} ${t.symbol} at ${t.account} on ${new Date(t.ts).toLocaleDateString(undefined, { dateStyle: "medium" })}`;
    const soldLater = t.side === "BUY" && logged.some((o) => o.side === "SELL" && o.symbol === t.symbol && o.account === t.account && o.ts > t.ts);
    if (!window.confirm(`Delete this ${what}? Your holdings and profit will change. This can’t be undone.${soldLater ? `\n\nYou sold ${t.symbol} there later, so your holding may go below zero.` : ""}${explained.includes(t.id) ? "\n\nIts journal entry is kept, without the link to this trade." : ""}`)) return;
    setChanged("");
    setFailed("");
    try {
      await api(`/trades/${encodeURIComponent(t.id)}`, { method: "DELETE" });
      if (editing?.id === t.id) setEditing(null);
      setChanged(`Deleted the ${t.symbol} trade.`);
    } catch (e) {
      setFailed(`Couldn’t delete the ${t.symbol} trade: ${(e as Error).message}`);
    }
    onChanged();
  }
  const trades = [...logged].sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts)); // they arrive in the order they were logged
  const [period, setPeriod] = useState(""); // "" is all time, "2026" a year, "2026-12" a month
  const [symbol, setSymbol] = useState("");
  const [tradeLimit, setTradeLimit] = useState(FEW);
  const [closedLimit, setClosedLimit] = useState(FEW);
  const startOver = () => { setTradeLimit(FEW); setClosedLimit(FEW); }; // a new filter starts with the newest again
  const explained = useLoad("journal", () => api<Entry[]>("/journal")).data?.map((e) => e.trade_id) ?? []; // trades with a journal entry
  const months = [...new Set(trades.map((t) => monthOf(t.ts)))].sort().reverse();
  const years = [...new Set(months.map((m) => m.slice(0, 4)))];
  const symbols = [...new Set(trades.map((t) => t.symbol))].sort();
  // A broker filter can take away the choice made here: show everything rather than nothing.
  const when = [...years, ...months].includes(period) ? period : "";
  const which = symbols.includes(symbol) ? symbol : "";
  const shows = (ts: string, of: string) => monthOf(ts).startsWith(when) && (!which || of === which);

  const shownTrades = trades.filter((t) => shows(t.ts, t.symbol));
  const closed = positions
    .filter((p) => !isOpen(p))
    // Newest first, so the first match is the one that closed the position.
    .flatMap((p) => { const last = trades.find((t) => t.account === p.account && t.symbol === p.symbol); return last ? [{ ...p, closed: last.ts }] : []; })
    .filter((p) => shows(p.closed, p.symbol))
    .sort((a, b) => Date.parse(b.closed) - Date.parse(a.closed));
  return (
    <>
      <div className="filters">
        <label>Period
          <select value={when} onChange={(e) => { setPeriod(e.target.value); startOver(); }}>
            <option value="">All time</option>
            {years.map((y) => (
              <optgroup key={y} label={y}>
                <option value={y}>All of {y}</option>
                {months.filter((m) => m.startsWith(y)).map((m) => (
                  <option key={m} value={m}>{new Date(`${m}-01`).toLocaleDateString(undefined, { timeZone: "UTC", month: "long", year: "numeric" })}</option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        <label>Symbol
          <select value={which} onChange={(e) => { setSymbol(e.target.value); startOver(); }}>
            <option value="">All symbols</option>
            {symbols.map((s) => <option key={s}>{s}</option>)}
          </select>
        </label>
      </div>
      <section>
        <div className="section-head">
          <h2>Closed positions</h2>
          <span className="muted">Listed under the month you closed them, with their profit from start to finish</span>
        </div>
        {closed.length === 0 ? <p className="muted">No positions closed{when || which ? " that match these filters" : " yet"}.</p> : (
          <div className="scroll" tabIndex={0} role="region" aria-label="Closed positions">
            <table>
              <thead>
                <tr><th>Closed</th><th>Symbol</th><th>Broker</th><th>Currency</th><th className="r">Realised</th><th className="r">Dividends</th><th className="r">Fees</th><th className="r">Overall profit</th></tr>
              </thead>
              <tbody>
                {closed.slice(0, closedLimit).map((p) => (
                  <tr key={`${p.account}/${p.symbol}`}>
                    <td>{new Date(p.closed).toLocaleDateString(undefined, { dateStyle: "medium" })}</td>
                    <th scope="row"><span className="named"><Logo symbol={p.symbol} name={p.symbol} /><a href={`#/stock/${encodeURIComponent(p.symbol)}`}>{p.symbol}</a></span></th>
                    <td>{p.account}</td>
                    <td>{p.currency}</td>
                    <td className={`r ${tone(p.realised)}`}>{signed(p.realised)}</td>
                    <td className="r">{money(p.dividends)}</td>
                    <td className="r">{money(p.fees)}</td>
                    <td className={`r strong ${tone(netPnl(p))}`}>{signed(netPnl(p))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <ShowMore what="closed positions" total={closed.length} limit={closedLimit} onLimit={setClosedLimit} />
      </section>
      {editing && <TradeForm key={editing.id} editing={editing} positions={positions} brokers={brokers} onClose={() => setEditing(null)} onSaved={(message) => { setChanged(message); setEditing(null); onChanged(); }} />}
      <section>
        <div className="section-head"><h2>Trades</h2><span role="status">{changed}</span></div>
        {failed && <p className="error" role="alert">{failed}</p>}
        {shownTrades.length === 0 ? <p className="muted">No trades match these filters.</p> : (
        <div className="scroll" tabIndex={0} role="region" aria-label="Trades">
          <table>
            <thead>
              <tr><th>Date</th><th>Symbol</th><th>Side</th><th className="r">Quantity</th><th className="r">Price</th><th className="r">Fee</th><th>Broker</th><th>Notes</th><th><span className="sr-only">Change</span></th></tr>
            </thead>
            <tbody>
              {shownTrades.slice(0, tradeLimit).map((t) => (
                <tr key={t.id}>
                  <td>{new Date(t.ts).toLocaleDateString(undefined, { dateStyle: "medium" })}</td>
                  <th scope="row"><span className="named"><Logo symbol={t.symbol} name={t.symbol} /><a href={`#/stock/${encodeURIComponent(t.symbol)}`}>{t.symbol}</a></span></th>
                  <td className={t.side === "BUY" ? "gain" : "loss"}>{t.side === "BUY" ? "Buy" : "Sell"}</td>
                  <td className="r">{num(t.quantity)}</td>
                  <td className="r">{money(t.price, t.currency)}</td>
                  <td className="r">{money(t.fee)}</td>
                  <td>{t.account}</td>
                  <td className="note">{t.notes} {explained.includes(t.id) && <a className="more" href={tradeJournal(t.id)}>Journal</a>}</td>
                  <td><button type="button" className="link" aria-label={`Edit ${t.symbol} trade`} onClick={() => { setChanged(""); setFailed(""); setEditing(t); }}>Edit</button> <button type="button" className="link" aria-label={`Delete ${t.symbol} trade`} onClick={() => remove(t)}>Delete</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        )}
        <ShowMore what="trades" total={shownTrades.length} limit={tradeLimit} onLimit={setTradeLimit} />
      </section>
    </>
  );
}

// A guessed date is only good to the month.
const exDate = (d: Dividend, year = true) => (d.guessed ? new Date(d.ex_date).toLocaleDateString(undefined, { timeZone: "UTC", month: "short", year: "numeric" }) : day(d.ex_date, year));

function Dividends({ rows, held, trades }: { rows: Shown["dividends"]; held: Position[]; trades: TradeRow[] }) {
  // Stocks that last paid before the first trade in them: often the date of that trade is wrong.
  const late = held.flatMap((p) => {
    const first = trades.filter((t) => t.symbol === p.symbol && t.account === p.account).map((t) => t.ts).sort()[0];
    return p.last_ex_date && first && p.last_ex_date < first ? [{ ...p, paid: p.last_ex_date, first }] : [];
  });
  return (
    <section>
      <details className="fold">
      <summary>
        <h2>Dividends</h2>
        <span className="muted">{rows.length === 0 ? "None so far" : "Worked out from the shares you held, before any tax"}</span>
      </summary>
      {rows.length === 0 ? <p className="muted">None so far.</p> : (
        <div className="scroll" tabIndex={0} role="region" aria-label="Dividends">
          <table>
            <thead>
              <tr><th>Ex-date</th><th>Symbol</th><th>Broker</th><th className="r">Shares</th><th className="r">Per share</th><th className="r">Amount</th><th>Pay date</th></tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={`${d.account}/${d.symbol}/${d.ex_date}`}>
                  <td>{exDate(d)}{d.upcoming && <span className="muted"> {d.guessed ? "Estimate" : "Upcoming"}</span>}</td>
                  <th scope="row"><span className="named"><Logo symbol={d.symbol} name={d.symbol} /><a href={`#/stock/${encodeURIComponent(d.symbol)}`}>{d.symbol}</a></span></th>
                  <td>{d.account}</td>
                  <td className="r">{num(d.shares)}</td>
                  <td className="r">{d.per_share === null ? "—" : `${d.traded} ${num(d.per_share)}`}</td>
                  <td className="r">{d.upcoming && d.amount !== null && <span className="muted">Estimate </span>}{money(d.amount, d.currency)}</td>
                  <td>{d.pay_date ? day(d.pay_date) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted note">You get a dividend if you held the share before its ex-date, so it counts as profit from that day. An estimated amount is the same as last time, and an estimated date is based on last year’s.</p>
      </details>
      {late.map((p) => (
        <p key={`${p.account}/${p.symbol}`}>{p.symbol} last paid on {day(p.paid)}, before your first trade at {p.account} on {new Date(p.first).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}, so it isn’t counted. Wrong date? <a className="more" href="#/portfolio/history">Edit the trade in History</a></p>
      ))}
    </section>
  );
}

function PositionsTable({ rows }: { rows: Shown["positions"] }) {
  return (
    <div className="scroll" tabIndex={0} role="region" aria-label="Positions">
      <table className="steady positions-table">
        <thead>
          <tr>
            <th>Symbol</th><th className="r">Quantity</th><th className="r">Price</th><th className="r">Value</th>
            <th className="r">Day profit</th><th className="r">Unrealised</th><th className="r">Overall profit</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={`${p.account}/${p.symbol}`}>
              <th scope="row"><span className="named"><Logo symbol={p.symbol} name={p.symbol} /><a href={`#/stock/${encodeURIComponent(p.symbol)}`}>{p.symbol}</a></span><small>{p.account}</small></th>
              <td className="r">{num(p.quantity)}</td>
              <td className="r">{p.price === null ? <span className="muted">No price</span> : money(p.price, p.traded)}<small>avg {money(p.average_cost)}</small></td>
              <td className="r">{money(p.market_value, p.currency)}</td>
              <td className={`r ${tone(p.day)}`}>{signed(p.day)}</td>
              <td className={`r ${tone(p.unrealised)}`}>{signed(p.unrealised)}{openPct(p) !== null && <small>{signed(openPct(p))}%</small>}</td>
              <td className={`r strong ${tone(netPnl(p))}`}>{signed(netPnl(p))}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
