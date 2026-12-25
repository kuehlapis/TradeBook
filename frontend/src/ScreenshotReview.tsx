import { useMemo, useState } from "react";
import { api, type Position, type TradeRow } from "./api";
import { BrokerInput } from "./Broker";
import { findDuplicates } from "./duplicates";
import { money, num } from "./format";
import { ReviewMonth } from "./ReviewMonth";
import { ReviewRow } from "./ReviewRow";
import { ScreenshotLine } from "./ScreenshotLine";
import { byMonth, missing, monthOf, wrongSum, type Row } from "./screenshotRows";

// What was read from the files of one broker.
export type Reading = { rows: Row[]; broker: string; files: { name: string; url: string; pdf: boolean }[] };
export type Saved = { held: Position[]; logged: TradeRow[] };

type Tab = "check" | "ready" | "logged";
const TABS: [Tab, string][] = [["check", "Needs checking"], ["ready", "Ready"], ["logged", "Already logged"]];
const SMALL = 20; // up to this many trades are simply listed: no months, no search
const symbolOf = (r: Row) => r.symbol.trim().toUpperCase();

// The user checks what was read against the files. Nothing is saved until they tick it.
export function ScreenshotReview({ read, saved: { held, logged }, brokers, busy, onSaving, onSaved }: { read: Reading; saved: Saved; brokers: string[]; busy: boolean; onSaving: () => void; onSaved: (done: number, failed: string, left: number) => void }) {
  const [rows, setRows] = useState(read.rows);
  const [stored, setStored] = useState<Row[]>([]); // saved from this list: still part of each month's total
  const [broker, setBroker] = useState(read.broker);
  const [since, setSince] = useState("");
  const [picked, setTab] = useState<Tab | null>(null);
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState(new Map<number, Tab>()); // and the list each was opened in: it stays there until Done

  const change = (test: (r: Row) => boolean, to: Partial<Row>) => setRows((now) => now.map((r) => (test(r) ? { ...r, ...to } : r)));
  const edit = (id: number, to: Partial<Row>) => change((r) => r.id === id, to);
  const already = (r: Row) => (r.kind === "position" ? held.find((p) => p.symbol === symbolOf(r) && p.account.toLowerCase() === broker.trim().toLowerCase()) : undefined);
  // A holding already includes the shares from its trades, so saving both would count them twice.
  // Files can overlap too, and then list the same holding twice.
  const twin = (r: Row, x: Row) => x.kind !== r.kind || (r.kind === "position" && Number(x.quantity) === Number(r.quantity) && Number(x.price) === Number(r.price));
  const bySymbol = useMemo(() => {
    const groups = new Map<string, Row[]>();
    for (const r of rows) groups.set(symbolOf(r), [...(groups.get(symbolOf(r)) ?? []), r]);
    return groups;
  }, [rows]);
  const holdings = rows.filter((r) => r.kind === "position");
  const same = (r: Row) => (r.kind === "trade" && holdings.length === 0 ? [] : (bySymbol.get(symbolOf(r)) ?? []).filter((x) => x.id !== r.id && twin(r, x) && symbolOf(x) && !already(x)));

  const trades = rows.filter((r) => r.kind === "trade");
  // The saved ones go first, so each answers for itself and not for an equal trade still in the list.
  const copies = useMemo(() => findDuplicates([...stored, ...rows].filter((r) => r.kind === "trade"), logged, broker), [stored, rows, logged, broker]);
  const isCopy = (r: Row) => Boolean(copies.get(r.id)?.sure) && !r.again;

  function notesOf(r: Row): string[] {
    const gaps = missing(r);
    const sum = wrongSum(r);
    const copy = copies.get(r.id);
    return [
      ...(gaps.length > 0 ? [`Check the ${gaps.join(", ")}.`] : []),
      ...(sum !== null ? [`${num(r.quantity)} × ${r.price} is ${money(sum)}, but the file’s total was read as ${money(r.total)}.`] : []),
      ...(copy && !r.again ? [copy.note] : []),
      ...(same(r).length > 0 ? ["Its shares may also be in the holding below. Tick only one of them."] : []),
    ];
  }
  const details = new Map(trades.map((r) => [r.id, { notes: notesOf(r), blocked: missing(r).length > 0 || (!r.include && same(r).some((x) => x.include)) }]));
  const place = (r: Row): Tab => editing.get(r.id) ?? (isCopy(r) ? "logged" : missing(r).length > 0 || (details.get(r.id)!.notes.length > 0 && !r.include) ? "check" : "ready");
  const lists: Record<Tab, Row[]> = { check: [], ready: [], logged: [] };
  for (const r of trades) lists[place(r)].push(r);

  const small = read.rows.filter((r) => r.kind === "trade").length <= SMALL;
  const tab = picked ?? (lists.check.length > 0 ? "check" : lists.ready.length > 0 ? "ready" : "logged");
  const wanted = search.trim().toUpperCase();
  const listed = (t: Tab) => lists[t].filter((r) => symbolOf(r).includes(wanted)).sort((a, b) => a.when.localeCompare(b.when));
  const months = byMonth([...stored, ...trades]);

  const chosen = rows.filter((r) => r.include && !already(r) && (r.kind === "position" || (!isCopy(r) && missing(r).length === 0)));
  // No warning on them, so they can be ticked together.
  const clear = [...listed("ready").filter((r) => !details.get(r.id)!.blocked), ...holdings.filter((r) => !already(r) && same(r).length === 0 && wrongSum(r) === null)];
  const all = clear.length > 0 && clear.every((r) => r.include);
  const tick = (some: Row[], include: boolean) => {
    const ids = new Set(some.filter((r) => !details.get(r.id)?.blocked).map((r) => r.id));
    change((r) => ids.has(r.id), { include });
  };
  const twice = chosen.some((r) => same(r).some((x) => x.include)); // possible by changing a symbol after ticking

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    onSaving();
    const left = [...lists.ready, ...clear.filter((r) => r.kind === "position")].filter((r) => !r.include).length;
    let done = 0;
    let failed = "";
    // Gone once saved, so trying again can't log it twice. The same shares in the other list go too.
    const gone = (some: Row[]) => {
      const ids = new Set(some.flatMap((r) => [r.id, ...same(r).map((x) => x.id)]));
      setRows((now) => now.filter((r) => !ids.has(r.id)));
      setStored((now) => [...now, ...some.filter((r) => r.kind === "trade")]);
      setEditing((now) => new Map([...now].filter(([id]) => !ids.has(id))));
      done += some.length;
    };
    const line = (r: Row) => ({ account: broker, symbol: r.symbol.trim(), quantity: r.quantity, currency: r.currency });
    try {
      const batch = chosen.filter((r) => r.kind === "trade").sort((a, b) => a.when.localeCompare(b.when));
      if (batch.length > 0) {
        const body = batch.map((r) => ({ ...line(r), side: r.side, price: r.price, fee: r.fee || "0", ts: new Date(r.when).toISOString(), repeat: copies.has(r.id) }));
        await api("/trades/batch", { method: "POST", body: JSON.stringify(body) }).catch((err: Error) => { throw new Error(`No trades were saved: ${err.message}`); });
        gone(batch);
      }
      for (const r of chosen.filter((x) => x.kind === "position")) {
        await api("/positions", { method: "POST", body: JSON.stringify({ ...line(r), average_cost: r.price, since }) }).catch((err: Error) => { throw new Error(`${r.symbol} wasn’t saved: ${err.message}`); });
        gone([r]);
      }
    } catch (err) {
      failed = (err as Error).message;
    } finally {
      onSaved(done, failed, left);
    }
  }

  const show = (r: Row, from: Tab) => editing.has(r.id)
    ? <ScreenshotLine key={r.id} row={r} copy={copies.get(r.id)} others={same(r)} onEdit={(to) => edit(r.id, to)} onDone={() => setEditing((now) => new Map([...now].filter(([id]) => id !== r.id)))} />
    : <ReviewRow key={r.id} row={r} notes={details.get(r.id)!.notes} disabled={details.get(r.id)!.blocked}
        onTick={from === "logged" ? undefined : (include) => edit(r.id, { include })}
        onEdit={from === "logged" ? undefined : () => setEditing((now) => new Map(now).set(r.id, from))}
        onAgain={from === "logged" ? () => edit(r.id, { again: true }) : undefined} />;

  if (rows.length === 0) return null;
  const count = trades.length + stored.length;
  return (
    // Enter in a box must not save hundreds of trades by accident: only the button saves.
    <form onSubmit={submit} onKeyDown={(e) => { if (e.key === "Enter" && e.target instanceof HTMLInputElement) e.preventDefault(); }}>
      {small
        ? <p><strong>Check each line against your file, fix anything that’s wrong, then tick it.</strong> Only ticked lines are saved. You can edit or delete them later in History.</p>
        : <p><strong>{count} trades found.</strong> Sort out the ones that need checking. Then compare each month’s count and totals with your statement, and tick it if they match. Only ticked trades are saved.</p>}
      <label>Broker<BrokerInput value={broker} used={brokers} onChange={setBroker} /></label>
      {!small && trades.length > 0 && (
        <div className="review-tools">
          <div role="group" aria-label="Which trades to show">
            {TABS.map(([t, name]) => <button key={t} type="button" className="range" aria-pressed={t === tab} onClick={() => setTab(t)}>{name} {lists[t].length}</button>)}
          </div>
          <label>Search by symbol<input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></label>
        </div>
      )}
      {clear.length > 0 && (small || tab === "ready" || trades.length === 0) && (
        <label className="pick"><input type="checkbox" checked={all} onChange={(e) => tick(clear, e.target.checked)} />Tick all {clear.length}{clear.length < rows.length && <span className="muted">Lines that need checking are left for you to decide.</span>}</label>
      )}
      <div className="review">
        {read.files.length > 0 && <div className="previews" role="group" aria-label="Your files" tabIndex={0}>
          {read.files.map((f) => (f.pdf
            ? <a key={f.url} href={f.url} target="_blank" rel="noreferrer">Open {f.name} in a new tab</a>
            : <img key={f.url} src={f.url} alt={f.name} />))}
        </div>}
        <div>
          {small && TABS.filter(([t]) => lists[t].length > 0).map(([t, name]) => (
            <div key={t}><h3>{name}</h3><ul>{listed(t).map((r) => show(r, t))}</ul></div>
          ))}
          {!small && trades.length > 0 && <div>
            {listed(tab).length === 0 && <p className="muted">{wanted ? `No ${wanted} trades here.` : tab === "check" ? "Nothing left to check." : "None."}</p>}
            {tab === "check"
              ? <ul>{listed(tab).map((r) => show(r, tab))}</ul>
              : months.map((month) => {
                const here = listed(tab).filter((r) => monthOf(r) === month.key);
                return here.length > 0 && <ReviewMonth key={month.key} month={month} rows={here} forceOpen={wanted !== ""} onTick={tab === "ready" ? (on) => tick(here, on) : undefined}>{() => here.map((r) => show(r, tab))}</ReviewMonth>;
              })}
          </div>}
          {holdings.length > 0 && <div>
            <h3>Holdings</h3>
            <label>Held since<input type="date" required={chosen.some((r) => r.kind === "position")} value={since} onChange={(e) => setSince(e.target.value)} /></label>
            <p className="muted">A rough date is fine. Dividends and this year’s profit are counted from then.</p>
            <ul>{holdings.map((r) => <ScreenshotLine key={r.id} row={r} before={already(r)} others={same(r)} onEdit={(to) => edit(r.id, to)} />)}</ul>
          </div>}
        </div>
      </div>
      <div className="save-bar">
        {twice && <p className="error" role="alert">You’ve ticked the same shares more than once. Untick one, or they will be counted twice.</p>}
        <button type="submit" disabled={busy || chosen.length === 0 || twice}>Save {chosen.length} {chosen.length === 1 ? "line" : "lines"}</button>
      </div>
    </form>
  );
}
