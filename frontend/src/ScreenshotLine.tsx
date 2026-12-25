import type { Position } from "./api";
import type { Match } from "./duplicates";
import { money, num } from "./format";
import { CURRENCIES, wrongSum, type Row } from "./screenshotRows";

// One trade or holding from the screenshot, as a form. before: the same holding, already saved. copy: a trade that looks like this one. others: the same shares elsewhere in the lists.
export function ScreenshotLine({ row: r, before, copy, others, onEdit, onDone }: { row: Row; before?: Position; copy?: Match; others: Row[]; onEdit: (change: Partial<Row>) => void; onDone?: () => void }) {
  const trade = r.kind === "trade";
  const skipped = Boolean(copy?.sure) && !r.again;
  const on = r.include && !before && !skipped;
  const blocked = !on && others.some((x) => x.include);
  const sum = wrongSum(r);
  const field = (k: "symbol" | "quantity" | "price" | "fee" | "when") => ({ value: r[k], required: on, onChange: (e: React.ChangeEvent<HTMLInputElement>) => onEdit({ [k]: e.target.value, ...(k === "when" && { timed: true, shown: "" }) }) });
  return (
    <li>
      <label className="pick"><input type="checkbox" checked={on} disabled={Boolean(before) || blocked || skipped} onChange={(e) => onEdit({ include: e.target.checked })} />{trade ? "I’ve checked this trade" : "I’ve checked this holding"}{before && <span className="muted">You already have {num(before.quantity)} at {before.account}. Log a trade to change it.</span>}</label>
      {copy && <p className={copy.sure ? "wide" : "wide doubt"}>{copy.note}{copy.sure && (r.again ? " You chose to log it again." : <> <button type="button" className="link" onClick={() => onEdit({ again: true })}>It’s a different trade</button></>)}</p>}
      {!before && others.length > 0 && <p className="muted wide">{trade ? "Tick this or the holding below, not both: that would count the shares twice." : others.some((x) => x.kind === "position") ? "This holding is listed more than once. Tick only one, or the shares will be counted twice." : "Tick this or its trades above, not both: that would count the shares twice. Choose the holding if your files don’t show every trade."}</p>}
      {sum !== null && <p className="wide doubt"><strong>Doesn’t add up.</strong> {num(r.quantity)} × {r.price} is {money(sum)}, but the total shown was read as {money(r.total)}. Check the quantity and price.</p>}
      <label>Symbol<input {...field("symbol")} /></label>
      {trade && <label>Side<select required={on} value={r.side} onChange={(e) => onEdit({ side: e.target.value })}><option value="">Choose</option><option value="BUY">Buy</option><option value="SELL">Sell</option></select></label>}
      <label>Quantity<input type="number" step="any" min="0" {...field("quantity")} /></label>
      <label>{trade ? "Price" : "Average cost"}<input type="number" step="any" min="0" {...field("price")} /></label>
      {trade && <label>Fee<input type="number" step="any" min="0" {...field("fee")} /></label>}
      <label>Currency<select required={on} value={r.currency} onChange={(e) => onEdit({ currency: e.target.value })}><option value="">Choose</option>{CURRENCIES.map((c) => <option key={c}>{c}</option>)}</select></label>
      {trade && <label className="when">Date and time<input type="datetime-local" {...field("when")} /></label>}
      {onDone && <button type="button" className="secondary done" onClick={onDone}>Done</button>}
      {r.shown && <p className="muted wide">Your local time. The file says {r.shown}.</p>}
    </li>
  );
}
