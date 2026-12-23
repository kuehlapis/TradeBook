import { useState } from "react";
import { api, ApiError, type Position, type TradeRow } from "./api";
import { BrokerInput } from "./Broker";
import { Dialog } from "./Dialog";
import { num, toLocal } from "./format";
import { FindMarket } from "./Market";

const EMPTY = { symbol: "", side: "BUY", quantity: "", price: "", fee: "0", currency: "USD", account: "", notes: "", ts: "" };
const localNow = () => toLocal(new Date());

// Logs a new trade, or changes the one given as `editing`.
export function TradeForm({ positions, brokers, editing, onSaved, onClose }: { positions: Position[]; brokers: string[]; editing?: TradeRow; onSaved: (message: string) => void; onClose: () => void }) {
  const [start] = useState(() => {
    if (!editing) return { ...EMPTY, account: brokers[0] ?? "", ts: localNow() };
    const { symbol, side, quantity, price, fee, currency, account, notes, ts } = editing;
    return { symbol, side: side as string, quantity, price, fee, currency, account, notes, ts: toLocal(new Date(ts)) };
  });
  const [form, setForm] = useState(start);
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
    <Dialog title={editing ? `Edit ${editing.symbol} trade` : "Log a trade"} warning={form !== start ? "Close this? What you typed will be lost." : undefined} onClose={onClose}>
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
        <p className="muted wide">{editing ? "Your holdings and profit update once you save." : "You can edit or delete it later in History."}</p>
        <div className="actions">
          <button type="submit" disabled={saving}>{saving ? "Saving…" : editing ? "Save changes" : "Save trade"}</button>
          {error && <span className="error" role="alert">{error}</span>}
          {copy && <button type="button" className="link" disabled={saving} onClick={(e) => submit(e, true)}>It’s a second trade, log it</button>}
        </div>
      </form>
    </Dialog>
  );
}
