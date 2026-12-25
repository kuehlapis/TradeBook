import { useState } from "react";
import { api, useLoad, type Loaded, type Performance, type Position, type Rate } from "./api";
import { day, isOpen, money, netPnl, signed, tone } from "./format";
import { LineChart } from "./LineChart";
import { join } from "./past";

const TODAY_MS = 60_000;
const RANGES = ["1D", "1W", "1M", "3M", "YTD", "1Y", "All"] as const;
type Range = (typeof RANGES)[number];
const PERIOD: Record<Range, string> = { "1D": "", "1W": "over the past week", "1M": "over the past month", "3M": "over the past 3 months", YTD: "this year", "1Y": "over the past year", All: "since your first trade" };

const atTime = (at: string) => new Date(at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

// The day whose close the range is measured from.
function startOf(range: Exclude<Range, "1D">, latest: string) {
  const d = new Date(latest);
  if (range === "All") return "";
  if (range === "YTD") return `${d.getUTCFullYear() - 1}-12-31`;
  if (range === "1W") d.setUTCDate(d.getUTCDate() - 7);
  else {
    const date = d.getUTCDate();
    d.setUTCMonth(d.getUTCMonth() - { "1M": 1, "3M": 3, "1Y": 12 }[range]);
    if (d.getUTCDate() !== date) d.setUTCDate(0); // 31 March less a month is the end of February
  }
  return d.toISOString().slice(0, 10);
}

// How the whole portfolio has done. `positions` are already in `ccy`.
export function PerformanceChart({ past, broker, trades, positions, ccy, rate }: { past: Loaded<Performance>; broker: string | null; trades: number; positions: Position[]; ccy: string; rate: Rate | null }) {
  const [range, setRange] = useState<Range>("1Y");
  const [show, setShow] = useState<"profit" | "value">("profit");
  const today = useLoad(range === "1D" ? `today ${trades}` : null, () => api<Performance>(`/performance?${new URLSearchParams({ today: "true", ...(broker !== null && { account: broker }) })}`), TODAY_MS);
  const { data, error, reload } = range === "1D" ? today : past;

  const all = data ? join(data, positions, ccy, rate) : [];
  // Today's first point is how the day began.
  const start = all.length ? (range === "1D" ? all[0].date : startOf(range, all[all.length - 1].date)) : "";
  const before = all.filter((p) => p.date <= start).length;
  const from = Math.max(0, before - 1);
  const base = before ? all[from].profit : 0; // nothing before the first trade
  const points = all.slice(from).map((p) => ({ date: p.date, value: show === "profit" ? p.profit - base : p.value }));
  const change = points.length ? points[points.length - 1].value - (show === "value" ? points[0].value : 0) : 0;

  const name = range === "1D" ? atTime : day;

  return (
    <section className="performance">
      <div className="section-head">
        <h2>Performance</h2>
        <div className="ranges" role="group" aria-label="What the chart shows">
          {(["profit", "value"] as const).map((s) => <button key={s} className="range" aria-pressed={s === show} onClick={() => setShow(s)}>{s === "profit" ? "Profit" : "Value"}</button>)}
        </div>
      </div>
      <div className="card">
        {error && !data ? (
          <div className="state" role="alert"><p className="error">Couldn’t load the chart: {error}</p><button className="secondary" onClick={reload}>Try again</button></div>
        ) : !data ? (
          <p className="muted" role="status">Loading the chart…</p>
        ) : points.length < 2 ? (
          <p className="muted">{data.days.length === 0 && data.missing.length > 0 ? "No price history found for these stocks." : range === "1D" ? "No prices for the latest trading day yet." : "The chart starts after your first two trading days."}</p>
        ) : (
          <LineChart
            points={points}
            tone={show === "profit" ? tone(change) : ""}
            label={`Portfolio ${show} in ${ccy} from ${name(points[0].date)} to ${name(points[points.length - 1].date)}, ending at ${money(points[points.length - 1].value)}.`}
            readout={(at) => {
              const { date, value } = points[at];
              const latest = at === points.length - 1;
              return show === "profit" ? (
                <>
                  <span className="muted">{range === "1D" ? `Day profit at ${name(date)}` : `Profit ${latest ? PERIOD[range] : `from ${day(points[0].date)} to ${day(date)}`}`}</span>
                  <strong className={tone(value)}>{ccy} {signed(value)}</strong>
                </>
              ) : (
                <>
                  <span className="muted">Value {range === "1D" ? "at" : "on"} {name(date)}</span>
                  <strong>{money(value, ccy)}</strong>
                </>
              );
            }}
          />
        )}
        <div className="ranges" role="group" aria-label="Time range">
          {RANGES.map((r) => <button key={r} className="range" aria-pressed={r === range} onClick={() => setRange(r)}>{r}</button>)}
        </div>
      </div>
      <p className="muted">{show === "profit" ? "Includes sold shares and dividends, less fees. Buying more doesn’t change it by itself." : "What your shares were worth each day. It rises when you buy and falls when you sell, and cash isn’t included."}</p>
      {range === "1D" && <p className="muted">Covers each exchange’s latest trading day, in your local time.</p>}
      {data && data.missing.length > 0 && <p className="muted">The chart leaves out {data.missing.join(", ")}: no price history found.</p>}
    </section>
  );
}
