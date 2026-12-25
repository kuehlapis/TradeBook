import { api, useLoad, type Move, type Position, type Rate } from "./api";
import { factor } from "./convert";
import { isOpen, money, signed, tone } from "./format";
import { Logo } from "./Logo";

type Company = { symbol: string; value: number; profit: number; base: number };

function live(positions: Position[], date: string): Company[] {
  const companies = new Map<string, Company>();
  for (const p of positions) {
    if (p.day === null || p.last_day !== date || (!isOpen(p) && Number(p.day) === 0)) continue; // no prices, or sold before today
    const c = companies.get(p.symbol) ?? { symbol: p.symbol, value: 0, profit: 0, base: 0 }; // one held at two brokers is one row
    companies.set(p.symbol, { ...c, value: c.value + Number(p.market_value ?? 0), profit: c.profit + Number(p.day), base: c.base + Number(p.day_base ?? 0) });
  }
  return [...companies.values()];
}

// How each company did on one day, the best first. `positions` are already in `ccy`, and give the latest day its live prices.
export function DayCompanies({ opened, date, latest, broker, trades, positions, ccy, rate }: { opened: Map<string, Promise<Move[]>>; date: string; latest: boolean; broker: string | null; trades: number; positions: Position[]; ccy: string; rate: Rate | null }) {
  const { data, error, reload } = useLoad(latest ? null : `day ${trades}`, () => {
    let moves = opened.get(date);
    if (!moves) {
      moves = api<Move[]>(`/performance/${date}${broker === null ? "" : `?account=${encodeURIComponent(broker)}`}`);
      opened.set(date, moves);
      moves.catch(() => opened.delete(date)); // so that trying again asks again
    }
    return moves;
  });
  const companies = latest ? live(positions, date) : data?.map((m) => {
    const by = factor(m.currency, ccy, rate);
    return { symbol: m.symbol, value: m.value * by, profit: m.profit * by, base: m.base * by };
  });
  if (!companies) return error
    ? <div role="alert"><p className="error">Couldn’t load that day: {error}</p><button className="secondary" onClick={reload}>Try again</button></div>
    : <p className="muted" role="status">Loading…</p>;
  return (
    <div className="scroll" tabIndex={0} role="region" aria-label="That day by company">
      <table className="day-table">
        <thead>
          <tr><th>Company</th><th className="r">Value</th><th className="r">Day profit</th></tr>
        </thead>
        <tbody>
          {companies.sort((a, b) => b.profit - a.profit).map((c) => (
            <tr key={c.symbol}>
              <th scope="row"><span className="named"><Logo symbol={c.symbol} name={c.symbol} /><a href={`#/stock/${encodeURIComponent(c.symbol)}`}>{c.symbol}</a></span></th>
              <td className="r">{money(c.value, ccy)}</td>
              <td className={`r strong ${tone(c.profit)}`}>{signed(c.profit)}{c.base > 0 && <small>{signed((c.profit / c.base) * 100)}%</small>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
