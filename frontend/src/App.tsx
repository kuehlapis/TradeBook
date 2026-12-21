import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Logo, LogoCredit } from "./Logo";
import { Telegram } from "./Telegram";
import { api, useEvery, useLive, ApiError, type Dividend, type Entry, type Position, type TradeRow, type User } from "./api";
import { money, num, signed, tone } from "./format";
import dusk from "./assets/dusk.jpg";
import { BrokerInput } from "./Broker";
import { Journal, tradeJournal } from "./Journal";
import { FindMarket, Home, Markets, NEWS } from "./Market";
import { forgetKey, GeminiKey, KeyPrompt } from "./GeminiKey";
import { ScreenshotImport } from "./ScreenshotImport";

const MarketDetail = lazy(() => import("./MarketDetail")); // the chart library loads only when a market is opened

const REFRESH_MS = 30_000;
const LIVE_MS = 10_000;

// "2026-12-18" is a date with no time: read it as UTC, or it could show as the day before.
const day = (v: string, year = true) => new Date(v).toLocaleDateString(undefined, { timeZone: "UTC", day: "numeric", month: "short", ...(year && { year: "numeric" }) });

const isOpen = (p: Position) => Number(p.quantity) !== 0;
// The API only prices open positions. A closed one needs no price: its result is already final.
const netPnl = (p: Position) => (isOpen(p) ? p.net_pnl : String(Number(p.realised) - Number(p.fees) + Number(p.dividends)));

const PAGES = { "#/": "Markets", "#/portfolio": "Portfolio", "#/journal": "Journal", "#/profile": "Profile", "#/admin": "Admin" } as const;
type Page = keyof typeof PAGES;
const HISTORY = "#/portfolio/history"; // a tab of the portfolio page
const SETTINGS = "#/profile/settings"; // a tab of the profile page. It opens on the API key
const PASSWORD = "#/profile/settings/password";
const TELEGRAM = "#/profile/settings/telegram";
const TRADE_JOURNAL = tradeJournal(""); // followed by a trade's id

function useHash(): string {
  const read = () => window.location.hash;
  const [page, setPage] = useState(read);
  useEffect(() => {
    const onChange = () => setPage(read());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return page;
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
  const [user, setUser] = useState<User | null | undefined>(undefined); // undefined = still checking
  const hash = useHash();

  const open = detailIn(hash);
  const detail = open && (user || !open.stock) && (
    <Suspense fallback={<p className="muted" role="status">Loading…</p>}><MarketDetail key={hash} {...open} signedIn={!!user} /></Suspense>
  );

  useEffect(() => {
    api<User>("/me").then(setUser).catch(() => setUser(null));
  }, []);
  const signOut = useCallback(() => {
    forgetKey(); // the next person on this computer must not use it
    api("/auth/logout", { method: "POST" }).then(() => setUser(null)).catch((e: Error) => window.alert(`You’re still signed in. ${e.message}`));
  }, []);

  if (user === undefined) return <main className="center muted" role="status">Loading…</main>;
  if (user === null) {
    const form = hash === "#/sign-in" ? "login" : hash === "#/get-started" ? "register" : null;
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
          <SignIn key={form} mode={form} onSignedIn={(u) => { forgetKey(); /* it may be someone else’s */ window.location.hash = "#/"; setUser(u); }} />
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

  const page: Page = hash in PAGES && (hash !== "#/admin" || user.is_admin) ? (hash as Page) : open?.stock || hash === HISTORY ? "#/portfolio" : hash.startsWith(TRADE_JOURNAL) ? "#/journal" : hash === SETTINGS || hash === PASSWORD || hash === TELEGRAM ? "#/profile" : "#/";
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
        {detail}
        {!detail && (page === "#/" || page === "#/portfolio") && <KeyPrompt key={page} userId={user.id} />}
        {!detail && page === "#/" && <Markets news={hash === NEWS} />}
        {!detail && page === "#/portfolio" && <Portfolio history={hash === HISTORY} onExpired={signOut} />}
        {page === "#/journal" && <Journal tradeId={hash.startsWith(TRADE_JOURNAL) ? decodeURIComponent(hash.slice(TRADE_JOURNAL.length)) : null} />}
        {page === "#/profile" && <Profile user={user} hash={hash} onUser={setUser} onSignOut={signOut} />}
        {page === "#/admin" && <Admin />}
      </main>
      <LogoCredit />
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
            <a href={SETTINGS} aria-current={hash === SETTINGS ? "page" : undefined}>API key</a>
            <a href={TELEGRAM} aria-current={hash === TELEGRAM ? "page" : undefined}>Telegram</a>
            <a href={PASSWORD} aria-current={hash === PASSWORD ? "page" : undefined}>Change password</a>
          </nav>
          {hash === PASSWORD ? (
            <section className="stack">
              <h2>Change password</h2>
              <p className="muted">This signs you out on your other devices and disconnects Telegram.</p>
              {changed ? <p role="status">Password changed.</p> : <ChangePassword onChanged={(u) => { onUser(u); setChanged(true); }} />}
            </section>
          ) : hash === TELEGRAM ? <Telegram /> : (
            <section className="stack">
              <h2>Gemini API key</h2>
              <GeminiKey />
            </section>
          )}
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

function Portfolio({ history, onExpired }: { history: boolean; onExpired: () => void }) {
  const [data, setData] = useState<{ positions: Position[]; dividends: Dividend[]; trades: TradeRow[]; at: Date } | null>(null);
  const [error, setError] = useState("");
  const [logging, setLogging] = useState<"form" | "screenshot" | null>(null);
  const [notice, setNotice] = useState("");
  useEffect(() => { if (logging) setNotice(""); }, [logging]);

  const refresh = useCallback(async () => {
    try {
      const [positions, dividends, trades] = await Promise.all([api<Position[]>("/positions"), api<Dividend[]>("/dividends"), api<TradeRow[]>("/trades")]);
      setData({ positions, dividends, trades, at: new Date() });
      setError("");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onExpired();
      else setError((e as Error).message);
    }
  }, [onExpired]);

  useEffect(() => { refresh(); }, [refresh]);
  useEvery(refresh, REFRESH_MS); // also catches trades added in another tab
  // Live prices land in the server's cache, so a fresh /positions recomputes values; at most every 10 seconds.
  const live = useLive(data?.positions.filter(isOpen).map((p) => p.symbol) ?? []);
  const lastLive = useRef(0);
  useEffect(() => {
    if (Object.keys(live).length === 0 || Date.now() - lastLive.current < LIVE_MS) return;
    lastLive.current = Date.now();
    refresh();
  }, [live, refresh]);

  const [broker, setBroker] = useState<string | null>(null); // null: all of them
  const brokers = [...new Set(data?.trades.map((t) => t.account))]; // the one used last comes first
  const here = (row: { account: string }) => broker === null || row.account === broker;
  const positions = data?.positions.filter(here) ?? [];
  const trades = data?.trades.filter(here) ?? [];
  const currencies = [...new Set(positions.map((p) => p.currency))].sort(); // never added together, so totals show one at a time
  const [chosen, setChosen] = useState("");
  const ccy = currencies.includes(chosen) ? chosen : currencies[0];
  const totals = positions.filter((p) => p.currency === ccy);
  const open = positions.filter(isOpen);

  return (
    <>
      <div className="title">
        <h1>Portfolio</h1>
        {!logging && (
          <div className="join">
            <button className="secondary" onClick={() => setLogging("screenshot")}>Upload screenshot</button>
            <button onClick={() => setLogging("form")}>Log trade</button>
          </div>
        )}
      </div>
      {logging === "form" && <TradeForm positions={data?.positions ?? []} brokers={brokers} onSaved={(message) => { setLogging(null); setNotice(message); refresh(); }} onClose={() => setLogging(null)} />}
      {!logging && <p className="notice" role="status">{notice}</p>}
      {logging === "screenshot" && <ScreenshotImport brokers={brokers} onSaved={refresh} onClose={() => setLogging(null)} />}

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
          {!logging && <button onClick={() => setLogging("form")}>Log your first trade</button>}
        </section>
      )}

      {data && data.positions.length > 0 && (
        <>
          <nav className="tabs" aria-label="Portfolio">
            <a href="#/portfolio" aria-current={history ? undefined : "page"}>Holdings</a>
            <a href={HISTORY} aria-current={history ? "page" : undefined}>History</a>
          </nav>
          {brokers.length > 1 && (
            <div className="ranges brokers" role="group" aria-label="Broker">
              {[null, ...brokers].map((b) => <button key={b ?? ""} className="range" aria-pressed={b === broker} onClick={() => setBroker(b)}>{b ?? "All brokers"}</button>)}
            </div>
          )}
          {history ? <History positions={positions} trades={trades} brokers={brokers} onChanged={refresh} /> : (
            <>
              {currencies.length > 1 && (
                <div className="ranges brokers" role="group" aria-label="Currency of the totals">
                  {currencies.map((c) => <button key={c} className="range" aria-pressed={c === ccy} onClick={() => setChosen(c)}>{c}</button>)}
                </div>
              )}
              <Summary ccy={ccy} rows={totals} dividends={data.dividends.filter(here)} />
              {broker === null && brokers.length > 1 && <Brokers positions={totals} />}
              <section className="ledger">
                <div className="section-head">
                  <h2>Positions</h2>
                  <span className="muted">Prices loaded at {data.at.toLocaleTimeString()}, refreshed every 30 seconds</span>
                </div>
                {open.length === 0 ? <p className="muted">No open positions.</p> : <PositionsTable rows={open} />}
              </section>
              <Dividends rows={data.dividends.filter(here)} held={open} trades={trades} />
            </>
          )}
        </>
      )}
    </>
  );
}

// One row per currency: adding USD to SGD would give a meaningless total.
function Summary({ ccy, rows, dividends }: { ccy: string; rows: Position[]; dividends: Dividend[] }) {
  const unpriced = rows.filter((p) => isOpen(p) && p.price === null).map((p) => p.symbol);
  const undated = rows.filter((p) => !unpriced.includes(p.symbol) && (p.day === null || p.ytd === null)).map((p) => p.symbol);
  const sum = (rows: Position[], pick: (p: Position) => string | null) => rows.reduce((total, p) => total + Number(pick(p) ?? 0), 0);
  const priced = rows.filter((p) => p.unrealised !== null);
  const cost = priced.reduce((total, p) => total + Math.abs(Number(p.cost)), 0);
  const dated = rows.filter((p) => p.day !== null);
  const next = dividends.filter((d) => d.upcoming && d.currency === ccy).at(-1); // newest first, so the last is the soonest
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
        <div><dt>Dividends</dt><dd>{money(sum(rows, (p) => p.dividends))}</dd></div>
        <div><dt>Fees paid</dt><dd>{money(sum(rows, (p) => p.fees))}</dd></div>
        <div><dt>Next dividend{next?.guessed && " (estimate)"}</dt><dd>{next ? <>{exDate(next, false)}<small>{next.symbol}</small></> : "—"}</dd></div>
      </dl>
      {unpriced.length > 0 && <p className="muted">Totals leave out {unpriced.join(", ")}: no price found.</p>}
      {undated.length > 0 && <p className="muted">Day profit and year to date leave out {undated.join(", ")}: no price history found.</p>}
      <p className="muted">Day profit covers the latest trading day. Overall profit is realised plus unrealised plus dividends, less fees.</p>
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
        <table>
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
  const [explained, setExplained] = useState<(string | null)[]>([]); // trades with a journal entry
  useEffect(() => { api<Entry[]>("/journal").then((all) => setExplained(all.map((e) => e.trade_id))).catch(() => {}); }, []);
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
          <select value={when} onChange={(e) => setPeriod(e.target.value)}>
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
          <select value={which} onChange={(e) => setSymbol(e.target.value)}>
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
                {closed.map((p) => (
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
              {shownTrades.map((t) => (
                <tr key={t.id}>
                  <td>{new Date(t.ts).toLocaleDateString(undefined, { dateStyle: "medium" })}</td>
                  <th scope="row"><a href={`#/stock/${encodeURIComponent(t.symbol)}`}>{t.symbol}</a></th>
                  <td>{t.side === "BUY" ? "Buy" : "Sell"}</td>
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
      </section>
    </>
  );
}

// A guessed date is only good to the month.
const exDate = (d: Dividend, year = true) => (d.guessed ? new Date(d.ex_date).toLocaleDateString(undefined, { timeZone: "UTC", month: "short", year: "numeric" }) : day(d.ex_date, year));

function Dividends({ rows, held, trades }: { rows: Dividend[]; held: Position[]; trades: TradeRow[] }) {
  // Stocks that last paid before the first trade in them: often the date of that trade is wrong.
  const late = held.flatMap((p) => {
    const first = trades.filter((t) => t.symbol === p.symbol && t.account === p.account).map((t) => t.ts).sort()[0];
    return p.last_ex_date && first && p.last_ex_date < first ? [{ ...p, paid: p.last_ex_date, first }] : [];
  });
  return (
    <section>
      <div className="section-head">
        <h2>Dividends</h2>
        <span className="muted">Worked out from the shares you held, before any tax</span>
      </div>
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
                  <th scope="row"><a href={`#/stock/${encodeURIComponent(d.symbol)}`}>{d.symbol}</a></th>
                  <td>{d.account}</td>
                  <td className="r">{num(d.shares)}</td>
                  <td className="r">{d.per_share === null ? "—" : num(d.per_share)}</td>
                  <td className="r">{d.upcoming && d.amount !== null && <span className="muted">Estimate </span>}{money(d.amount, d.currency)}</td>
                  <td>{d.pay_date ? day(d.pay_date) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {late.map((p) => (
        <p key={`${p.account}/${p.symbol}`}>{p.symbol} last paid on {day(p.paid)}, before your first trade at {p.account} on {new Date(p.first).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}, so it isn’t counted. Wrong date? <a className="more" href="#/portfolio/history">Edit the trade in History</a></p>
      ))}
      <p className="muted note">You get a dividend if you held the share before its ex-date, so it counts as profit from that day. An estimated amount is the same as last time, and an estimated date is based on last year’s.</p>
    </section>
  );
}

function PositionsTable({ rows }: { rows: Position[] }) {
  return (
    <div className="scroll" tabIndex={0} role="region" aria-label="Positions">
      <table>
        <thead>
          <tr>
            <th>Symbol</th><th>Broker</th>
            <th className="r">Quantity</th><th className="r">Average cost</th><th className="r">Price</th><th className="r">Value</th><th className="r">Day profit</th><th className="r">Unrealised</th>
            <th className="r">Realised</th><th className="r">Dividends</th><th className="r">Year to date</th><th className="r">Overall profit</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={`${p.account}/${p.symbol}`}>
              <th scope="row"><span className="named"><Logo symbol={p.symbol} name={p.symbol} /><a href={`#/stock/${encodeURIComponent(p.symbol)}`}>{p.symbol}</a></span></th>
              <td>{p.account}</td>
              <td className="r">{num(p.quantity)}</td>
              <td className="r">{money(p.average_cost)}</td>
              <td className="r">{p.price === null ? <span className="muted">No price</span> : money(p.price)}</td>
              <td className="r">{money(p.market_value, p.currency)}</td>
              <td className={`r ${tone(p.day)}`}>{signed(p.day)}</td>
              <td className={`r ${tone(p.unrealised)}`}>{signed(p.unrealised)}</td>
              <td className={`r ${tone(p.realised)}`}>{signed(p.realised)}</td>
              <td className="r">{money(p.dividends)}</td>
              <td className={`r ${tone(p.ytd)}`}>{signed(p.ytd)}</td>
              <td className={`r strong ${tone(netPnl(p))}`}>{signed(netPnl(p))}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const EMPTY = { symbol: "", side: "BUY", quantity: "", price: "", fee: "0", currency: "USD", account: "", notes: "", ts: "" };
// What a date-and-time box expects: local time, to the minute.
const toLocal = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
const localNow = () => toLocal(new Date());

// Logs a new trade, or changes the one given as `editing`.
function TradeForm({ positions, brokers, editing, onSaved, onClose }: { positions: Position[]; brokers: string[]; editing?: TradeRow; onSaved: (message: string) => void; onClose: () => void }) {
  const [form, setForm] = useState(() => {
    if (!editing) return { ...EMPTY, account: brokers[0] ?? "", ts: localNow() };
    const { symbol, side, quantity, price, fee, currency, account, notes, ts } = editing;
    return { symbol, side: side as string, quantity, price, fee, currency, account, notes, ts: toLocal(new Date(ts)) };
  });
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [copy, setCopy] = useState(false); // the server already has this exact trade
  const set = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.SyntheticEvent, repeat = false) {
    e.preventDefault();
    setSaving(true);
    setError("");
    setCopy(false);
    try {
      // The box shows no seconds, so an untouched time is sent back as it was.
      const ts = editing && form.ts === toLocal(new Date(editing.ts)) ? editing.ts : new Date(form.ts).toISOString();
      const body = JSON.stringify({ ...form, fee: form.fee || "0", ts, ...(!editing && { repeat }) });
      if (editing) {
        await api(`/trades/${encodeURIComponent(editing.id)}`, { method: "PUT", body });
        onSaved(`Saved your changes to the ${editing.symbol} trade.`);
        return;
      }
      await api("/trades", { method: "POST", body });
      onSaved(`Saved your ${form.symbol.toUpperCase()} trade at ${form.account}.`);
    } catch (err) {
      setCopy(!editing && err instanceof ApiError && err.status === 409);
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  const at = positions.find((p) => p.symbol === form.symbol.trim().toUpperCase() && p.account.toLowerCase() === form.account.trim().toLowerCase());
  // What they hold without the trade being changed.
  const own = editing && at && editing.symbol === at.symbol && editing.account === at.account ? Number(editing.quantity) * (editing.side === "BUY" ? 1 : -1) : 0;
  const held = Math.max(0, Number(at?.quantity ?? 0) - own);
  const short = form.side === "SELL" && form.symbol && form.account && Number(form.quantity) > held;

  return (
    <section>
      <div className="section-head">
        <h2>{editing ? `Edit ${editing.symbol} trade` : "Log a trade"}</h2>
        <span className="muted">{editing ? "Your holdings and profit update once you save." : "You can edit or delete it later in History."}</span>
      </div>
      <form onSubmit={(e) => submit(e)} className="trade-form">
        <label className="half">Broker<BrokerInput value={form.account} used={brokers} onChange={(account) => setForm({ ...form, account })} /></label>
        <label className="half">Date and time<input required type="datetime-local" max={localNow()} value={form.ts} onChange={set("ts")} /></label>
        <FindMarket
          field={{ value: form.symbol, onChange: (symbol) => setForm((now) => ({ ...now, symbol })) }}
          // Singapore listings are priced in SGD and US ones in USD. Others keep what was chosen.
          onAdd={(symbol) => setForm((now) => ({ ...now, symbol, currency: symbol.endsWith(".SI") ? "SGD" : symbol.includes(".") ? now.currency : "USD" }))}
        />
        <label>Side
          <select value={form.side} onChange={set("side")}><option value="BUY">Buy</option><option value="SELL">Sell</option></select>
        </label>
        <label>Quantity<input required type="number" step="any" min="0" value={form.quantity} onChange={set("quantity")} /></label>
        <label>Price<input required type="number" step="any" min="0" value={form.price} onChange={set("price")} /></label>
        <label>Fee<input type="number" step="any" min="0" value={form.fee} onChange={set("fee")} /></label>
        <label>Currency
          <select value={form.currency} onChange={set("currency")}><option>USD</option><option>SGD</option></select>
        </label>
        <label className="half">Why I took it<input value={form.notes} onChange={set("notes")} /></label>
        {short && <p className="wide" role="status">You hold {num(String(held))} {form.symbol.toUpperCase()} at {form.account}, so this would open a short position. Check the broker if that’s not what you meant.</p>}
        <div className="actions">
          <button type="submit" disabled={saving}>{saving ? "Saving…" : editing ? "Save changes" : "Save trade"}</button>
          <button type="button" className="secondary" onClick={onClose}>{editing ? "Cancel" : "Close"}</button>
          {error && <span className="error" role="alert">{error}</span>}
          {copy && <button type="button" className="link" disabled={saving} onClick={(e) => submit(e, true)}>It’s a second trade, log it</button>}
        </div>
      </form>
    </section>
  );
}
