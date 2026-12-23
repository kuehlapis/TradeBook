import { useState } from "react";
import { api, type Position, type TradeRow } from "./api";
import { BrokerInput } from "./Broker";
import { findDuplicates } from "./duplicates";
import { ScreenshotLine } from "./ScreenshotLine";
import { wrongSum, type Row } from "./screenshotRows";

// What was read from the files of one broker.
export type Reading = { rows: Row[]; broker: string; files: { name: string; url: string; pdf: boolean }[] };
export type Saved = { held: Position[]; logged: TradeRow[] };

// The user checks what was read against the files. Nothing is saved until they tick it.
export function ScreenshotReview({ read, saved: { held, logged }, brokers, busy, onSaving, onSaved }: { read: Reading; saved: Saved; brokers: string[]; busy: boolean; onSaving: () => void; onSaved: (done: number, failed: string) => void }) {
  const [rows, setRows] = useState(read.rows);
  const [broker, setBroker] = useState(read.broker);
  const [since, setSince] = useState("");

  const edit = (id: number, change: Partial<Row>) => setRows((now) => now.map((r) => (r.id === id ? { ...r, ...change } : r)));
  const already = (r: Row) => (r.kind === "position" ? held.find((p) => p.symbol === r.symbol.trim().toUpperCase() && p.account.toLowerCase() === broker.trim().toLowerCase()) : undefined);
  // A holding already includes the shares from its trades, so saving both would count them twice.
  // Files can overlap too, and then list the same holding twice.
  const twin = (r: Row, x: Row) => x.kind !== r.kind || (r.kind === "position" && Number(x.quantity) === Number(r.quantity) && Number(x.price) === Number(r.price));
  const same = (r: Row) => rows.filter((x) => x.id !== r.id && twin(r, x) && x.symbol.trim() && x.symbol.trim().toUpperCase() === r.symbol.trim().toUpperCase() && !already(x));
  const copies = findDuplicates(rows.filter((r) => r.kind === "trade"), logged, broker);
  const isCopy = (r: Row) => Boolean(copies.get(r.id)?.sure) && !r.again;
  const skipping = rows.filter(isCopy).length;
  const chosen = rows.filter((r) => r.include && !already(r) && !isCopy(r));
  const clear = rows.filter((r) => !already(r) && (!copies.has(r.id) || r.again) && same(r).length === 0 && wrongSum(r) === null); // no warning on them
  const all = clear.length > 0 && clear.every((r) => r.include);
  const tickAll = (include: boolean) => setRows((now) => now.map((r) => (clear.some((x) => x.id === r.id) ? { ...r, include } : r)));
  const twice = chosen.some((r) => same(r).some((x) => x.include)); // possible by changing a symbol after ticking

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    onSaving();
    let done = 0;
    let failed = "";
    try {
      for (const r of [...chosen].sort((a, b) => a.when.localeCompare(b.when))) {
        const { symbol, side, quantity, price, currency } = r;
        const line = { account: broker, symbol: symbol.trim(), quantity, currency };
        await (r.kind === "position"
          ? api("/positions", { method: "POST", body: JSON.stringify({ ...line, average_cost: price, since }) })
          : api("/trades", { method: "POST", body: JSON.stringify({ ...line, side, price, fee: r.fee || "0", ts: new Date(r.when).toISOString(), repeat: copies.has(r.id) }) }))
          .catch((err: Error) => { throw new Error(`${symbol} wasn’t saved: ${err.message}`); });
        // Gone once saved, so trying again can't log it twice. The same shares in the other list go too.
        const twins = same(r).map((x) => x.id);
        setRows((now) => now.filter((x) => x.id !== r.id && !twins.includes(x.id)));
        done++;
      }
    } catch (err) {
      failed = (err as Error).message;
    } finally {
      onSaved(done, failed);
    }
  }

  if (rows.length === 0) return null;
  return (
    <form onSubmit={submit}>
      <p><strong>Check each line against your file, fix anything that’s wrong, then tick it.</strong> Only ticked lines are saved. You can edit or delete them later in History.</p>
      {skipping > 0 && <p>{skipping} {skipping === 1 ? "trade is" : "trades are"} already in your portfolio and will be skipped.</p>}
      <label>Broker<BrokerInput value={broker} used={brokers} onChange={setBroker} /></label>
      {clear.length > 0 && (
        <label className="pick"><input type="checkbox" checked={all} onChange={(e) => tickAll(e.target.checked)} />Tick all{clear.length < rows.length && <span className="muted">Lines with a warning are left for you to decide.</span>}</label>
      )}
      <div className="review">
        {read.files.length > 0 && <div className="previews" role="group" aria-label="Your files" tabIndex={0}>
          {read.files.map((f) => (f.pdf
            ? <a key={f.url} href={f.url} target="_blank" rel="noreferrer">Open {f.name} in a new tab</a>
            : <img key={f.url} src={f.url} alt={f.name} />))}
        </div>}
        <div>
          {(["trade", "position"] as const).filter((kind) => rows.some((r) => r.kind === kind)).map((kind) => (
            <div key={kind}>
              <h3>{kind === "trade" ? "Trades" : "Holdings"}</h3>
              {kind === "position" && (
                <>
                  <label>Held since<input type="date" required={chosen.some((r) => r.kind === "position")} value={since} onChange={(e) => setSince(e.target.value)} /></label>
                  <p className="muted">A rough date is fine. Dividends and this year’s profit are counted from then.</p>
                </>
              )}
              <ul>{rows.filter((r) => r.kind === kind).map((r) => <ScreenshotLine key={r.id} row={r} before={already(r)} copy={copies.get(r.id)} others={same(r)} onEdit={(change) => edit(r.id, change)} />)}</ul>
            </div>
          ))}
        </div>
      </div>
      {twice && <p className="error" role="alert">You’ve ticked the same shares more than once. Untick one, or they will be counted twice.</p>}
      <button type="submit" disabled={busy || chosen.length === 0 || twice}>Save {chosen.length} {chosen.length === 1 ? "line" : "lines"}</button>
    </form>
  );
}
