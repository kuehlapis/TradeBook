import { useState, type ReactNode } from "react";
import { money } from "./format";
import type { Month, Row } from "./screenshotRows";

const name = (key: string) => (key ? new Date(`${key}-01T00:00`).toLocaleDateString(undefined, { month: "long", year: "numeric" }) : "No date");

// A month of trades, closed until asked for. Its totals cover the whole file, to compare with a statement. rows: the ones listed here.
export function ReviewMonth({ month, rows, forceOpen, onTick, children }: { month: Month; rows: Row[]; forceOpen: boolean; onTick?: (on: boolean) => void; children: () => ReactNode }) {
  const [opened, setOpened] = useState(false);
  const open = opened || forceOpen;
  const ticked = rows.filter((r) => r.include).length;
  const title = name(month.key);
  return (
    <section className="month">
      <div className="month-head">
        {onTick && <label className="tick"><input type="checkbox" aria-label={`Tick the ${rows.length} trades listed for ${title}`} checked={ticked === rows.length} ref={(box) => { if (box) box.indeterminate = ticked > 0 && ticked < rows.length; }} onChange={(e) => onTick(e.target.checked)} /></label>}
        <button type="button" aria-expanded={open} onClick={() => setOpened(!open)}>
          <strong>{title}</strong>
          <span>{month.count} {month.count === 1 ? "trade" : "trades"} in the file{rows.length < month.count && <span className="muted">, {rows.length} here</span>}</span>
          {month.totals.map((t) => <span key={t.currency} className="figures">Bought {money(t.bought, t.currency)} · Sold {money(t.sold, t.currency)}</span>)}
        </button>
      </div>
      {open && <ul>{children()}</ul>}
    </section>
  );
}
