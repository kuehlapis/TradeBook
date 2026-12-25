import { money, num } from "./format";
import { inFile, type Row } from "./screenshotRows";

const when = (r: Row) => (r.when ? new Date(inFile(r)).toLocaleString(undefined, { day: "2-digit", month: "short", ...(inFile(r).slice(0, 4) !== String(new Date().getFullYear()) && { year: "numeric" }), ...(r.timed && { hour: "2-digit", minute: "2-digit" }) }) : "No date");

// One trade on one line. notes: why it needs a look. onAgain: it was taken for a logged trade, and the user can say it isn't.
export function ReviewRow({ row: r, notes, disabled, onTick, onEdit, onAgain }: { row: Row; notes: string[]; disabled: boolean; onTick?: (on: boolean) => void; onEdit?: () => void; onAgain?: () => void }) {
  const what = `${r.side === "SELL" ? "Sell" : r.side === "BUY" ? "Buy" : "Buy or sell?"} ${r.symbol || "No symbol"}`;
  return (
    <li className="review-row">
      {onTick ? <label className="tick"><input type="checkbox" aria-label={`Save: ${what}, ${when(r)}`} checked={r.include && !disabled} disabled={disabled} onChange={(e) => onTick(e.target.checked)} /></label> : <span />}
      <span className="muted">{when(r)}</span>
      <strong>{what}</strong>
      <span className="figures">{r.quantity ? num(r.quantity) : "?"} @ {r.price || "?"} {r.currency}{Number(r.fee) > 0 && <span className="muted"> + {money(r.fee)} fee</span>}</span>
      {onEdit ? <button type="button" className="link" aria-label={`Edit ${what}, ${when(r)}`} onClick={onEdit}>Edit</button> : onAgain && <button type="button" className="link" onClick={onAgain}>It’s a different trade</button>}
      {notes.length > 0 && <span className="notes">{notes.join(" ")}</span>}
    </li>
  );
}
