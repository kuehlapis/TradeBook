import { useState } from "react";
import { api, type Position, type TradeRow } from "./api";
import { BrokerInput } from "./Broker";
import { findDuplicates } from "./duplicates";
import { ScreenshotLine } from "./ScreenshotLine";
import type { Row } from "./screenshotRows";

export type Reading = { rows: Row[]; broker: string; held: Position[]; logged: TradeRow[]; preview: string; skipped: number; problems: string[] };

// The user checks what was read against the picture. Nothing is saved until they tick it.
export function ScreenshotReview({ read, brokers, onSaving, onSaved }: { read: Reading; brokers: string[]; onSaving: () => void; onSaved: (done: number, failed: string) => void }) {
  const [rows, setRows] = useState(read.rows);
  const [logged, setLogged] = useState(read.logged);
  const [broker, setBroker] = useState(read.broker);
  const [since, setSince] = useState("");
  const [saving, setSaving] = useState(false);

  const edit = (id: number, change: Partial<Row>) => setRows((now) => now.map((r) => (r.id === id ? { ...r, ...change } : r)));
  const already = (r: Row) => (r.kind === "position" ? read.held.find((p) => p.symbol === r.symbol.trim().toUpperCase() && p.account.toLowerCase() === broker.trim().toLowerCase()) : undefined);
  // A holding already includes the shares from its trades, so saving both would count them twice.
  const same = (r: Row) => rows.filter((x) => x.kind !== r.kind && x.symbol.trim() && x.symbol.trim().toUpperCase() === r.symbol.trim().toUpperCase() && !already(x));
  const copies = findDuplicates(rows.filter((r) => r.kind === "trade"), logged, broker);
  const isCopy = (r: Row) => Boolean(copies.get(r.id)?.sure) && !r.again;
  const skipping = rows.filter(isCopy).length;
  const chosen = rows.filter((r) => r.include && !already(r) && !isCopy(r));
  const twice = chosen.some((r) => same(r).some((x) => x.include)); // possible by changing a symbol after ticking

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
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
      setSaving(false);
      onSaved(done, failed);
      // So what was just saved, even if its answer got lost, counts as logged if a line is still here.
      api<TradeRow[]>("/trades").then(setLogged).catch(() => {});
    }
  }

  if (rows.length === 0) return null;
  return (
    <form onSubmit={submit}>
      <p><strong>Check each line against your screenshot, fix anything that’s wrong, then tick it.</strong> Only ticked lines are saved. You can edit or delete them later in History.</p>
      {skipping > 0 && <p>{skipping} {skipping === 1 ? "trade is" : "trades are"} already in your portfolio and will be skipped.</p>}
      <label>Broker<BrokerInput value={broker} used={brokers} onChange={setBroker} /></label>
      <div className="review">
        <img src={read.preview} alt="The screenshot you chose" />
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
      {twice && <p className="error" role="alert">You’ve ticked a holding and its trades. Untick one, or the shares will be counted twice.</p>}
      <button type="submit" disabled={saving || chosen.length === 0 || twice}>Save {chosen.length} {chosen.length === 1 ? "line" : "lines"}</button>
    </form>
  );
}
