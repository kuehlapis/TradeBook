import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Position, type TradeRow, type User } from "./api";

const REFRESH_MS = 30_000;

const money = (v: string | null, ccy = "") =>
  v === null ? "—" : `${ccy} ${Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`.trim();
const num = (v: string | null) => (v === null ? "—" : Number(v).toLocaleString(undefined, { maximumFractionDigits: 4 }));
const tone = (v: string | null) => (v === null || Number(v) === 0 ? "" : Number(v) > 0 ? "up" : "down");

export default function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined); // undefined = still checking

  useEffect(() => {
    api<User>("/me").then(setUser).catch(() => setUser(null));
  }, []);

  if (user === undefined) return <main className="center">Loading…</main>;
  if (user === null) return <SignIn onSignedIn={setUser} />;
  if (user.must_change_password)
    return (
      <main className="center">
        <h1>Choose a new password</h1>
        <p className="muted">Your password was reset. Enter the temporary one, then pick your own.</p>
        <ChangePassword onChanged={setUser} />
      </main>
    );
  return <Dashboard user={user} onUser={setUser} onSignOut={() => api("/auth/logout", { method: "POST" }).then(() => setUser(null))} />;
}

function SignIn({ onSignedIn }: { onSignedIn: (u: User) => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [invite, setInvite] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const registering = mode === "register";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      onSignedIn(await api<User>(`/auth/${mode}`, { method: "POST", body: JSON.stringify(registering ? { email, password, invite } : { email, password }) }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="center">
      <h1>Portfolio Tracker</h1>
      <p className="muted">Log your trades and see live P&amp;L.</p>
      <form onSubmit={submit} className="auth-form">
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
        {registering && (
          <label>Invite code<input autoComplete="off" value={invite} onChange={(e) => setInvite(e.target.value)} /></label>
        )}
        <button type="submit" disabled={busy}>{busy ? "…" : registering ? "Create account" : "Sign in"}</button>
        {error && <p className="error" role="alert">{error}</p>}
      </form>
      <button className="link" onClick={() => { setMode(registering ? "login" : "register"); setError(""); }}>
        {registering ? "Have an account? Sign in" : "New here? Create an account"}
      </button>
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
    <form onSubmit={submit} className="auth-form">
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

  const invite = () =>
    run(async () => {
      const r = await api<{ code: string }>("/admin/invites", { method: "POST" });
      return { label: "Invite code (works once, expires in 7 days)", secret: r.code };
    });

  function reset(e: React.FormEvent) {
    e.preventDefault();
    if (!confirm(`Reset the password for ${email}? They will be signed out everywhere.`)) return;
    run(async () => {
      const r = await api<{ temporary_password: string }>("/admin/reset-password", { method: "POST", body: JSON.stringify({ email }) });
      return { label: `Temporary password for ${email}`, secret: r.temporary_password };
    });
  }

  return (
    <section>
      <h2>Admin</h2>
      <form onSubmit={reset} className="trade-form">
        <button type="button" disabled={busy} onClick={invite}>Create invite code</button>
        <label className="wide">User's email<input required type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <button type="submit" disabled={busy}>Reset password</button>
      </form>
      <div role="status">{result && <p>{result.label}: <code>{result.secret}</code> <small>Copy it now. It won't be shown again.</small></p>}</div>
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}

function Dashboard({ user, onUser, onSignOut }: { user: User; onUser: (u: User) => void; onSignOut: () => void }) {
  const [positions, setPositions] = useState<Position[]>([]);
  const [trades, setTrades] = useState<TradeRow[]>([]);
  const [changing, setChanging] = useState(false);
  const [updated, setUpdated] = useState<Date | null>(null);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [p, t] = await Promise.all([api<Position[]>("/positions"), api<TradeRow[]>("/trades")]);
      setPositions(p);
      setTrades(t);
      setUpdated(new Date());
      setError("");
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onSignOut();
      else setError((e as Error).message);
    }
  }, [onSignOut]);

  useEffect(() => {
    refresh();
    // shortcut: polling every 30s; upgrade to WebSocket push (spec week 2) for tick-level updates.
    const id = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(id);
  }, [refresh]);

  const open = positions.filter((p) => Number(p.quantity) !== 0);
  const closed = positions.filter((p) => Number(p.quantity) === 0);

  return (
    <main>
      <header>
        <h1>Portfolio</h1>
        <span className="muted">{user.email}</span>
        <button className="link" aria-expanded={changing} onClick={() => setChanging(!changing)}>Change password</button>
        <button className="link" onClick={onSignOut}>Sign out</button>
      </header>

      {changing && <ChangePassword onChanged={(u) => { onUser(u); setChanging(false); }} />}
      {user.is_admin && <Admin />}

      <TradeForm onSaved={refresh} />

      <section>
        <h2>
          Positions <small className="muted">{updated && `prices as of ${updated.toLocaleTimeString()}, refresh every 30s`}</small>
        </h2>
        {error && <p className="error" role="alert">{error}</p>}
        {open.length === 0 ? (
          <p className="muted">No open positions. Log a trade above.</p>
        ) : (
          <PositionsTable rows={open} />
        )}
        {closed.length > 0 && (
          <>
            <h3>Closed</h3>
            <PositionsTable rows={closed} />
          </>
        )}
      </section>

      <section>
        <h2>Trades</h2>
        {trades.length === 0 ? (
          <p className="muted">No trades yet.</p>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr><th>Date</th><th>Symbol</th><th>Side</th><th className="r">Qty</th><th className="r">Price</th><th className="r">Fee</th><th>Account</th><th>Notes</th></tr>
              </thead>
              <tbody>
                {trades.map((t) => (
                  <tr key={t.id}>
                    <td>{new Date(t.ts).toLocaleString()}</td>
                    <td>{t.symbol}</td>
                    <td className={t.side === "BUY" ? "up" : "down"}>{t.side}</td>
                    <td className="r">{num(t.quantity)}</td>
                    <td className="r">{money(t.price, t.currency)}</td>
                    <td className="r">{money(t.fee)}</td>
                    <td>{t.account}</td>
                    <td>{t.notes}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}

function PositionsTable({ rows }: { rows: Position[] }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Symbol</th><th>Account</th><th className="r">Qty</th><th className="r">Avg cost</th><th className="r">Price</th>
            <th className="r">Value</th><th className="r">Unrealised</th><th className="r">Realised</th><th className="r">Net P&amp;L</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={`${p.account}/${p.symbol}`}>
              <td>{p.symbol}</td>
              <td>{p.account}</td>
              <td className="r">{num(p.quantity)}</td>
              <td className="r">{money(p.average_cost)}</td>
              <td className="r">{p.price === null ? <span title="No price found for this symbol">—</span> : money(p.price)}</td>
              <td className="r">{money(p.market_value, p.currency)}</td>
              <td className={`r ${tone(p.unrealised)}`}>{money(p.unrealised)}</td>
              <td className={`r ${tone(p.realised)}`}>{money(p.realised)}</td>
              <td className={`r ${tone(p.net_pnl)}`}><strong>{money(p.net_pnl, p.currency)}</strong></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const EMPTY = { symbol: "", side: "BUY", quantity: "", price: "", fee: "0", currency: "USD", account: "main", notes: "" };

function TradeForm({ onSaved }: { onSaved: () => void }) {
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const set = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError("");
    try {
      await api("/trades", { method: "POST", body: JSON.stringify(form) });
      setForm({ ...EMPTY, account: form.account, currency: form.currency });
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <section>
      <h2>Log a trade</h2>
      <form onSubmit={submit} className="trade-form">
        <label>Symbol<input required value={form.symbol} onChange={set("symbol")} placeholder="AAPL or D05.SI" /></label>
        <label>Side
          <select value={form.side} onChange={set("side")}><option>BUY</option><option>SELL</option></select>
        </label>
        <label>Quantity<input required type="number" step="any" min="0" value={form.quantity} onChange={set("quantity")} /></label>
        <label>Price<input required type="number" step="any" min="0" value={form.price} onChange={set("price")} /></label>
        <label>Fee<input type="number" step="any" min="0" value={form.fee} onChange={set("fee")} /></label>
        <label>Currency
          <select value={form.currency} onChange={set("currency")}><option>USD</option><option>SGD</option></select>
        </label>
        <label>Account<input required value={form.account} onChange={set("account")} /></label>
        <label className="wide">Why I took it<input value={form.notes} onChange={set("notes")} /></label>
        <button type="submit" disabled={saving}>{saving ? "Saving…" : "Save trade"}</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
