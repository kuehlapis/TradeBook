import { useState } from "react";
import { api, type ReadScreenshot, type ReadTrade, type TradeRow } from "./api";
import { BrokerInput } from "./Broker";

type Row = { id: number; include: boolean; logged: string; symbol: string; side: string; quantity: string; price: string; fee: string; currency: string; when: string };

const CURRENCIES = ["USD", "SGD"];
const MAX_EDGE = 2400;

// Shrinks and re-saves the picture as a JPEG. That also drops hidden details, such as where a photo was taken.
async function toJpeg(file: File): Promise<Blob> {
  const image = await createImageBitmap(file).catch(() => { throw new Error("That file isn’t an image this browser can open."); });
  const scale = Math.min(1, MAX_EDGE / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(image.width * scale);
  canvas.height = Math.round(image.height * scale);
  canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("That image couldn’t be prepared."))), "image/jpeg", 0.9));
}

const sameDay = (a: string, b: string) => new Date(a).toDateString() === new Date(b).toDateString();

function toRow(t: ReadTrade, id: number, trades: TradeRow[]): Row {
  const when = t.date ? `${t.date}T${t.time ?? "12:00"}` : "";
  const logged = trades.find((o) => o.symbol === t.symbol?.toUpperCase() && o.side === t.side && Number(o.quantity) === Number(t.quantity) && Number(o.price) === Number(t.price) && (!when || sameDay(o.ts, when)))?.account ?? "";
  return { id, include: !logged, logged, symbol: t.symbol ?? "", side: t.side ?? "", quantity: t.quantity ?? "", price: t.price ?? "", fee: t.fee ?? "0", currency: t.currency && CURRENCIES.includes(t.currency) ? t.currency : "", when };
}

export function ScreenshotImport({ brokers, onSaved, onClose }: { brokers: string[]; onSaved: () => void; onClose: () => void }) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [broker, setBroker] = useState("");
  const [skipped, setSkipped] = useState(0);
  const [preview, setPreview] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  async function read(file: File | undefined) {
    if (!file) return;
    setBusy("Reading your screenshot. This can take up to a minute.");
    setError("");
    setSaved("");
    setRows(null);
    try {
      const jpeg = await toJpeg(file);
      setPreview((old) => { if (old) URL.revokeObjectURL(old); return URL.createObjectURL(jpeg); });
      const body = new FormData();
      body.append("file", jpeg, "screenshot.jpg");
      const { broker: seen, trades: found } = await api<ReadScreenshot>("/screenshots", { method: "POST", body });
      const trades = await api<TradeRow[]>("/trades"); // fetched now, so trades saved a moment ago count as already logged
      const usable = found.filter((t) => !t.currency || CURRENCIES.includes(t.currency));
      setBroker(brokers.find((b) => b.toLowerCase() === seen?.toLowerCase()) ?? seen?.slice(0, 40) ?? "");
      setSkipped(found.length - usable.length);
      setRows(usable.map((t, i) => toRow(t, i, trades)));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  const edit = (id: number, change: Partial<Row>) => setRows((now) => now!.map((r) => (r.id === id ? { ...r, ...change } : r)));
  const chosen = rows?.filter((r) => r.include) ?? [];

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy("Saving…");
    setError("");
    let done = 0;
    try {
      for (const r of [...chosen].sort((a, b) => a.when.localeCompare(b.when))) {
        const { symbol, side, quantity, price, currency } = r;
        await api("/trades", { method: "POST", body: JSON.stringify({ account: broker, symbol: symbol.trim(), side, quantity, price, currency, fee: r.fee || "0", ts: new Date(r.when).toISOString() }) })
          .catch((err: Error) => { throw new Error(`${symbol} wasn’t saved: ${err.message}`); });
        setRows((now) => now!.filter((x) => x.id !== r.id)); // gone once saved, so trying again can't log it twice
        done++;
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
      if (done) {
        setSaved(`Saved ${done} ${done === 1 ? "trade" : "trades"}.`);
        onSaved();
      }
    }
  }

  return (
    <section>
      <div className="section-head"><h2>Log trades from a screenshot</h2></div>
      <div className="card shot">
        <label>Screenshot of your broker’s filled orders
          <input type="file" accept="image/*" disabled={Boolean(busy)} onChange={(e) => { read(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        <p className="muted">The picture is sent to Google’s Gemini AI to be read. Daybook doesn’t keep it, but Google may. Crop out your name and account number first.</p>
        <p role="status">{busy || saved}</p>
        {error && <p className="error" role="alert">{error}</p>}
        {skipped > 0 && <p>{skipped} {skipped === 1 ? "trade was" : "trades were"} left out: Daybook only supports USD and SGD.</p>}
        {rows && rows.length === 0 && !saved && <p>No completed trades found in that screenshot.</p>}
        {rows && rows.length > 0 && (
          <form onSubmit={save}>
            <p><strong>Check every figure against your screenshot.</strong> AI can misread numbers, and saved trades can’t be edited or deleted.</p>
            <label>Broker these trades were made at<BrokerInput value={broker} used={brokers} onChange={setBroker} /></label>
            <div className="review">
              <img src={preview} alt="The screenshot you chose" />
              <ul>
                {rows.map((r) => {
                  const field = (k: "symbol" | "quantity" | "price" | "fee" | "when") => ({ value: r[k], required: r.include, disabled: !r.include, onChange: (e: React.ChangeEvent<HTMLInputElement>) => edit(r.id, { [k]: e.target.value }) });
                  return (
                    <li key={r.id}>
                      <label className="pick"><input type="checkbox" checked={r.include} onChange={(e) => edit(r.id, { include: e.target.checked })} />Log this trade{r.logged && <span className="muted">Looks already logged at {r.logged}</span>}</label>
                      <label>Symbol<input {...field("symbol")} /></label>
                      <label>Side<select required={r.include} disabled={!r.include} value={r.side} onChange={(e) => edit(r.id, { side: e.target.value })}><option value="">Choose</option><option value="BUY">Buy</option><option value="SELL">Sell</option></select></label>
                      <label>Quantity<input type="number" step="any" min="0" {...field("quantity")} /></label>
                      <label>Price<input type="number" step="any" min="0" {...field("price")} /></label>
                      <label>Fee<input type="number" step="any" min="0" {...field("fee")} /></label>
                      <label>Currency<select required={r.include} disabled={!r.include} value={r.currency} onChange={(e) => edit(r.id, { currency: e.target.value })}><option value="">Choose</option>{CURRENCIES.map((c) => <option key={c}>{c}</option>)}</select></label>
                      <label className="when">Date and time<input type="datetime-local" {...field("when")} /></label>
                    </li>
                  );
                })}
              </ul>
            </div>
            <button type="submit" disabled={Boolean(busy) || chosen.length === 0}>Save {chosen.length} {chosen.length === 1 ? "trade" : "trades"}</button>
          </form>
        )}
        <button type="button" className="secondary" onClick={onClose}>Close</button>
      </div>
    </section>
  );
}
