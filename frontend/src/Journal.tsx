import type { IChartApi } from "lightweight-charts";
import { useCallback, useEffect, useState } from "react";
import { api, type Entry, type TradeRow } from "./api";
import { money, num } from "./format";

const MAX_WIDTH = 1600;
const MAX_BYTES = 500_000; // the server's limit

export const tradeJournal = (id: string) => `#/journal/trade/${encodeURIComponent(id)}`;
const onDay = (ts: string) => new Date(ts).toLocaleDateString(undefined, { dateStyle: "medium" });
const describe = (t: TradeRow) => `${t.side === "BUY" ? "Bought" : "Sold"} ${num(t.quantity)} at ${money(t.price, t.currency)}, ${onDay(t.ts)}, ${t.account}`;

// The chart as it looks now, drawings included, on a solid background with a title above it.
export async function capture(chart: IChartApi, title: string, details: string): Promise<Blob> {
  const shot = chart.takeScreenshot(true); // true: with the drawings, which sit on the top layer
  const scale = Math.min(1, MAX_WIDTH / shot.width);
  const unit = (shot.width * scale) / chart.timeScale().width(); // one CSS pixel, so the title matches the chart's own text
  const head = 60 * unit;
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(shot.width * scale);
  canvas.height = Math.round(shot.height * scale + head);
  const c = canvas.getContext("2d")!;
  const style = getComputedStyle(document.documentElement);
  const font = getComputedStyle(document.body).fontFamily;
  c.fillStyle = style.getPropertyValue("--color-paper");
  c.fillRect(0, 0, canvas.width, canvas.height);
  c.fillStyle = style.getPropertyValue("--color-ink");
  c.font = `600 ${18 * unit}px ${font}`;
  c.fillText(title, 12 * unit, 26 * unit);
  c.fillStyle = style.getPropertyValue("--color-muted");
  c.font = `${12 * unit}px ${font}`;
  c.fillText(details, 12 * unit, 46 * unit);
  c.drawImage(shot, 0, head, canvas.width, canvas.height - head);
  for (const quality of [0.9, 0.7, 0.4]) {
    const jpeg = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", quality));
    if (jpeg && jpeg.size <= MAX_BYTES) return jpeg;
  }
  throw new Error("This chart couldn’t be captured.");
}

function NoteForm({ symbol, trades, start, action, onSave, onClose }: {
  symbol: string; trades: TradeRow[]; start?: Entry; action: string;
  onSave: (note: string, tradeId: string) => Promise<unknown>; onClose: () => void;
}) {
  const [note, setNote] = useState(start?.note ?? "");
  const [tradeId, setTradeId] = useState(start?.trade_id ?? "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const own = trades.filter((t) => t.symbol === symbol);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await onSave(note, tradeId);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }
  return (
    <form className="stack" onSubmit={submit}>
      <label>What you saw, and why it matters<textarea autoFocus rows={5} maxLength={5000} value={note} onChange={(e) => setNote(e.target.value)} /></label>
      {own.length > 0 ? (
        <label>Trade it belongs to
          <select value={tradeId} onChange={(e) => setTradeId(e.target.value)}>
            <option value="">No trade</option>
            {own.map((t) => <option key={t.id} value={t.id}>{describe(t)}</option>)}
          </select>
        </label>
      ) : <p className="muted">You have no trades in {symbol} yet. You can link one later from your journal.</p>}
      {error && <p className="error" role="alert">Couldn’t save: {error}</p>}
      <div className="join">
        <button disabled={busy}>{action}</button>
        <button type="button" className="secondary" onClick={onClose}>Cancel</button>
      </div>
    </form>
  );
}

// Shown under the chart after a capture.
export function SaveCapture({ symbol, picture, onClose }: { symbol: string; picture: Blob; onClose: () => void }) {
  const [url, setUrl] = useState("");
  const [trades, setTrades] = useState<TradeRow[] | null>(null);
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    const made = URL.createObjectURL(picture);
    setUrl(made);
    return () => URL.revokeObjectURL(made);
  }, [picture]);
  useEffect(() => { api<TradeRow[]>("/trades").then(setTrades).catch(() => setTrades([])); }, []); // can still be linked later

  if (saved) return <section className="card capture" role="status"><p>Saved to your journal. <a className="more" href="#/journal">Open your journal</a></p></section>;
  return (
    <section className="card entry capture">
      {url && <img src={url} alt="The captured chart" />}
      <div>
        <h2>Save to your journal</h2>
        {trades && (
          <NoteForm symbol={symbol} trades={trades} action="Save entry" onClose={onClose}
            onSave={async (note, tradeId) => {
              const body = new FormData();
              body.append("file", picture, "chart.jpg");
              body.append("symbol", symbol);
              body.append("note", note);
              if (tradeId) body.append("trade_id", tradeId);
              await api("/journal", { method: "POST", body });
              setSaved(true);
            }} />
        )}
      </div>
    </section>
  );
}

export function Journal({ tradeId }: { tradeId: string | null }) {
  const [data, setData] = useState<{ entries: Entry[]; trades: TradeRow[] } | null>(null);
  const [error, setError] = useState("");
  const [symbol, setSymbol] = useState("");
  const [editing, setEditing] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const [entries, trades] = await Promise.all([api<Entry[]>("/journal"), api<TradeRow[]>("/trades")]);
      setData({ entries, trades });
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function remove(entry: Entry) {
    if (!window.confirm(`Delete this ${entry.symbol} entry and its picture? This can’t be undone.`)) return;
    await api(`/journal/${entry.id}`, { method: "DELETE" }).catch((e: Error) => setError(e.message));
    load();
  }

  const symbols = [...new Set(data?.entries.map((e) => e.symbol))].sort();
  const which = symbols.includes(symbol) ? symbol : "";
  const shown = data?.entries.filter((e) => (tradeId ? e.trade_id === tradeId : !which || e.symbol === which)) ?? [];
  return (
    <>
      <h1>Journal</h1>
      {error && (
        <section className="state" role="alert">
          <p className="error">Something went wrong with your journal: {error}</p>
          <button className="secondary" onClick={load}>Try again</button>
        </section>
      )}
      {!data && !error && <div className="skeleton" role="status" aria-label="Loading your journal"><span /><span /><span /></div>}
      {data && data.entries.length === 0 && (
        <section className="state">
          <h2>No entries yet</h2>
          <p>Open a chart, draw or write on it, then choose “Save to journal”.</p>
          <a className="button" href="#/">Find a chart</a>
        </section>
      )}
      {tradeId && data && data.entries.length > 0 && <p className="muted">{shown.length ? "Showing the entries for one trade." : "No entries for this trade."} <a className="more" href="#/journal">Show all entries</a></p>}
      {!tradeId && symbols.length > 1 && (
        <div className="filters">
          <label>Symbol
            <select value={which} onChange={(e) => setSymbol(e.target.value)}>
              <option value="">All symbols</option>
              {symbols.map((s) => <option key={s}>{s}</option>)}
            </select>
          </label>
        </div>
      )}
      {shown.map((e) => {
        const trade = data!.trades.find((t) => t.id === e.trade_id);
        const traded = data!.trades.some((t) => t.symbol === e.symbol);
        const image = `/api/journal/${e.id}/image`;
        return (
          <article className="card entry" key={e.id}>
            <a href={image} target="_blank" rel="noopener"><img src={image} alt={`${e.symbol} chart saved on ${onDay(e.created_at)}. Opens full size.`} loading="lazy" /></a>
            <div>
              <h2><a href={`#/${traded ? "stock" : "market"}/${encodeURIComponent(e.symbol)}`}>{e.symbol}</a></h2>
              <p className="muted">Saved {onDay(e.created_at)}</p>
              {editing === e.id ? (
                <NoteForm symbol={e.symbol} trades={data!.trades} start={e} action="Save changes" onClose={() => setEditing(null)}
                  onSave={async (note, trade_id) => {
                    await api(`/journal/${e.id}`, { method: "PATCH", body: JSON.stringify({ note, trade_id: trade_id || null }) });
                    await load();
                    setEditing(null);
                  }} />
              ) : (
                <>
                  {trade && <p className="trade">{describe(trade)}</p>}
                  {e.note ? <p className="written">{e.note}</p> : <p className="muted">No explanation written.</p>}
                  <div className="join">
                    <button className="secondary" onClick={() => setEditing(e.id)}>Edit</button>
                    <button className="link" onClick={() => remove(e)}>Delete</button>
                  </div>
                </>
              )}
            </div>
          </article>
        );
      })}
    </>
  );
}
