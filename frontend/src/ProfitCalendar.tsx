import { useMemo, useState } from "react";
import type { Loaded, Move, Performance, Position, Rate } from "./api";
import { DayCompanies } from "./DayCompanies";
import { fmt, signed, tone } from "./format";
import { byDay } from "./past";

// Dates here are calendar days: always read and written as UTC.
const show = (date: string, options: Intl.DateTimeFormatOptions) => new Date(date).toLocaleDateString(undefined, { timeZone: "UTC", ...options });
const weekday = (date: string) => (new Date(date).getUTCDay() + 6) % 7; // Monday is 0
const shift = (month: string, by: number) => { const d = new Date(`${month}-01`); d.setUTCMonth(d.getUTCMonth() + by); return d.toISOString().slice(0, 7); };
// Short enough for a small square: "+48.00", "+1,234", "−12.3K"
const short = (v: number) => fmt(v, { signDisplay: "exceptZero", ...(Math.abs(v) >= 10_000 ? { notation: "compact", maximumFractionDigits: 1 } : Math.abs(v) >= 100 ? { maximumFractionDigits: 0 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 }) });

// Each day's profit in a month, and how each company did on the day picked. `positions` are already in `ccy`.
export function ProfitCalendar({ past, broker, trades, positions, ccy, rate }: { past: Loaded<Performance>; broker: string | null; trades: number; positions: Position[]; ccy: string; rate: Rate | null }) {
  const [pickedMonth, setMonth] = useState(""); // "": the latest
  const [pickedDay, setDay] = useState("");
  const { data, error, reload } = past;
  // Days already opened, so going back to one is instant. Forgotten when a trade is added or the past loads again.
  const opened = useMemo(() => new Map<string, Promise<Move[]>>(), [data, trades]);
  if (!data) return (
    <section>
      <div className="section-head"><h2>Daily profit</h2></div>
      <div className="card calendar">{error ? <div role="alert"><p className="error">Couldn’t load the calendar: {error}</p><button className="secondary" onClick={reload}>Try again</button></div> : <p className="muted" role="status">Loading the calendar…</p>}</div>
    </section>
  );

  const all = byDay(data, positions, ccy, rate);
  if (all.length === 0) return null; // the chart above says why
  const moves = new Map(all.map((d) => [d.date, d]));
  const latest = all[all.length - 1].date;
  const first = all[0].date.slice(0, 7);
  const month = pickedMonth || latest.slice(0, 7);
  const picked = moves.get(pickedDay) ?? moves.get(latest)!;
  const total = all.reduce((sum, d) => (d.date.startsWith(month) ? sum + d.profit : sum), 0);

  const columns = all.some((d) => weekday(d.date) > 4) ? 7 : 5; // weekends only for something that trades on them, such as crypto
  const length = new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5)), 0)).getUTCDate();
  const dates = Array.from({ length }, (_, i) => `${month}-${String(i + 1).padStart(2, "0")}`).filter((d) => weekday(d) < columns);
  const names = Array.from({ length: columns }, (_, i) => show(`2024-01-0${i + 1}`, { weekday: "short" })); // 1 January 2024 was a Monday

  return (
    <section>
      <div className="section-head">
        <h2>Daily profit</h2>
        <span className="muted">Pick a day to see how each company did</span>
      </div>
      <div className="card calendar">
        <div className="calendar-head">
          <button type="button" className="range" aria-label="Month before" disabled={month <= first} onClick={() => setMonth(shift(month, -1))}>‹</button>
          <h3 aria-live="polite">{show(`${month}-01`, { month: "long", year: "numeric" })}</h3>
          <button type="button" className="range" aria-label="Month after" disabled={month >= latest.slice(0, 7)} onClick={() => setMonth(shift(month, 1))}>›</button>
          <strong className={tone(total)}>{ccy} {signed(total)}</strong>
        </div>
        <div className="calendar-days" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
          {names.map((n) => <span key={n} className="muted" aria-hidden="true">{n}</span>)}
          {dates.map((date, i) => {
            const d = moves.get(date);
            const place = i === 0 ? { gridColumnStart: weekday(date) + 1 } : undefined;
            const number = Number(date.slice(8));
            if (!d) return <span key={date} className="day" style={place}>{number}</span>; // closed, or still to come
            const percent = d.base > 0 ? `${signed((d.profit / d.base) * 100)}%` : "";
            return (
              <button key={date} type="button" className={`day ${tone(d.profit)}`} style={place} aria-pressed={d === picked} aria-label={`${show(date, { dateStyle: "full" })}: ${ccy} ${signed(d.profit)} ${percent}`} onClick={() => setDay(date)}>
                <span>{number}</span><strong>{short(d.profit)}</strong><small>{percent}</small>
              </button>
            );
          })}
        </div>
      </div>
      <div className="section-head day-head">
        <h3>{show(picked.date, { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</h3>
        <strong className={tone(picked.profit)}>{ccy} {signed(picked.profit)}</strong>
      </div>
      <DayCompanies key={picked.date} opened={opened} date={picked.date} latest={picked.date === latest} broker={broker} trades={trades} positions={positions} ccy={ccy} rate={rate} />
    </section>
  );
}
