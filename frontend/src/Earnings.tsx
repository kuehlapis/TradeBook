import { useEffect, useState } from "react";
import { api, type Earnings, type EarningsRow, type NextReport, type Report } from "./api";
import { fmt, tone } from "./format";

const SOON = 30; // days ahead that get a heads-up
const RECENT = 7; // days a result stays in the list
const eps = (v: number | null) => (v === null ? "—" : fmt(v, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const big = (v: number | null) => (v === null ? "—" : fmt(v, { notation: "compact", maximumFractionDigits: 1 }));
// The date as written, at the exchange: never shifted to the reader's timezone.
const day = (at: string) => new Date(`${at.slice(0, 10)}T00:00Z`).toLocaleDateString(undefined, { timeZone: "UTC", dateStyle: "medium" });
const inDays = (n: number) => (n === 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`);
const ago = (n: number) => (n === 0 ? "today" : n === 1 ? "yesterday" : `${n} days ago`);

export function verdict({ actual, expected, surprise }: Report) {
  if (expected === null) return "No forecast";
  const by = surprise === null ? "" : ` by ${fmt(Math.abs(surprise), { maximumFractionDigits: 1 })}%`;
  return actual > expected ? `Beat${by}` : actual < expected ? `Missed${by}` : "As expected";
}
export const beat = (r: Report) => (r.expected === null ? 0 : r.actual - r.expected);

const When = ({ next }: { next: NextReport }) => <>{next.estimated ? "Expected" : "Reports"} {inDays(next.days)}, {day(next.at)}</>;

// The heads-up above the watchlist.
export function EarningsSoon({ watched }: { watched: string }) {
  const [rows, setRows] = useState<EarningsRow[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let current = true;
    api<EarningsRow[]>("/earnings").then((r) => { if (current) { setRows(r); setError(false); } }).catch(() => current && setError(true));
    return () => { current = false; };
  }, [watched]);

  const coming = (rows ?? []).filter((r) => r.next).sort((a, b) => a.next!.days - b.next!.days);
  const soon = coming.filter((r) => r.next!.days <= SOON);
  const out = (rows ?? []).filter((r) => r.last && r.last.days >= -RECENT).sort((a, b) => b.last!.days - a.last!.days);
  const listed = soon.length > 0 ? soon : coming.slice(0, 1); // nothing soon: at least say what is next
  const failed = rows?.filter((r) => r.failed).map((r) => r.symbol) ?? [];
  const href = (r: EarningsRow) => `#/${r.held ? "stock" : "market"}/${encodeURIComponent(r.symbol)}`;
  return (
    <section>
      <h2>Earnings reports</h2>
      {error ? <p className="muted">Couldn’t load earnings dates. They’ll be tried again next time you open this page.</p>
        : !rows ? <p className="muted" role="status">Checking when your stocks report…</p>
        : out.length + listed.length === 0 ? <p className="muted">No report dates for the stocks on your watchlist.</p>
        : (
          <ul className="card reports">
            {out.map((r) => (
              <li key={`${r.symbol}-out`}><a href={href(r)}>
                <span><strong>{r.name}</strong> {r.symbol}</span>
                <span>Reported {ago(-r.last!.days)}</span>
                <span className={tone(beat(r.last!))}>{verdict(r.last!)}</span>
              </a></li>
            ))}
            {listed.map((r) => (
              <li key={r.symbol}><a href={href(r)}>
                <span><strong>{r.name}</strong> {r.symbol}</span>
                <span className={r.next!.days <= 7 ? "near" : undefined}><When next={r.next!} /></span>
                <span>{r.next!.expected === null ? "" : `Forecast ${eps(r.next!.expected)} a share`}</span>
              </a></li>
            ))}
          </ul>
        )}
      {failed.length > 0 && <p className="muted">No earnings dates right now for {failed.join(", ")}.</p>}
    </section>
  );
}

// Everything about one company's results, under its chart.
export function EarningsPanel({ data }: { data: Earnings }) {
  if (data.failed) return <p className="muted">Couldn’t load this company’s earnings. Try again in a few minutes.</p>;
  if (!data.next && data.past.length === 0 && data.quarters.length === 0) return null; // an index or a fund
  return (
    <section>
      <h2>Earnings</h2>
      {data.next && (
        <p className="next-report">
          <strong><When next={data.next} /></strong>
          <span>{data.next.expected !== null && `Analysts forecast ${eps(data.next.expected)} a share. `}{data.next.estimated && "The company hasn’t confirmed the date."}</span>
        </p>
      )}
      <div className="results">
        {data.past.length > 0 && (
          <div className="scroll" tabIndex={0} role="region" aria-label="Earnings per share">
            <table>
              <caption>Earnings per share</caption>
              <thead><tr><th>Reported</th><th className="r">Forecast</th><th className="r">Actual</th><th className="r">Result</th></tr></thead>
              <tbody>
                {data.past.slice(0, 8).map((r) => (
                  <tr key={r.at}><td>{day(r.at)}</td><td className="r">{eps(r.expected)}</td><td className="r">{eps(r.actual)}</td><td className={`r ${tone(beat(r))}`}>{verdict(r)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data.quarters.length > 0 && (
          <div className="scroll" tabIndex={0} role="region" aria-label="Revenue and profit">
            <table>
              <caption>Revenue and profit{data.currency && `, ${data.currency}`}</caption>
              <thead><tr><th>Quarter ended</th><th className="r">Revenue</th><th className="r">Net profit</th><th className="r">Profit margin</th></tr></thead>
              <tbody>
                {data.quarters.map((q) => (
                  <tr key={q.ended}><td>{day(q.ended)}</td><td className="r">{big(q.revenue)}</td><td className="r">{big(q.profit)}</td><td className="r">{q.revenue && q.profit !== null ? `${fmt((q.profit / q.revenue) * 100, { maximumFractionDigits: 1 })}%` : "—"}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <p className="muted note">Forecasts are the average of analysts’ estimates. Figures from Yahoo Finance may be late or incomplete.</p>
    </section>
  );
}
