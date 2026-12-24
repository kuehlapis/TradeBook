import { api, useLoad, type Position } from "./api";
import { isOpen, money, netPnl, signed, tone } from "./format";

const REFRESH_MS = 30_000;

// What makes up your profit in one stock, with a row for each broker.
export function Holding({ symbol }: { symbol: string }) {
  const { data, error } = useLoad("positions", () => api<Position[]>("/positions"), REFRESH_MS);
  const rows = data?.filter((p) => p.symbol === symbol);
  if (rows?.length === 0) return null;
  return (
    <section className="holding">
      <div className="section-head"><h2>Your profit</h2></div>
      {!rows && (error ? <p className="error" role="alert">Couldn’t load your profit: {error}</p> : <p className="muted" role="status">Loading…</p>)}
      {rows && (
        <>
          <div className="scroll" tabIndex={0} role="region" aria-label="Your profit">
            <table className="steady brokers-table">
              <thead>
                <tr><th>Broker</th><th className="r">Unrealised</th><th className="r">Realised</th><th className="r">Dividends</th><th className="r">Fees</th><th className="r">Overall profit</th><th className="r">Year to date</th></tr>
              </thead>
              <tbody>
                {rows.map((p) => {
                  const unrealised = isOpen(p) ? p.unrealised : "0"; // closed positions aren't priced
                  return (
                    <tr key={p.account}>
                      <th scope="row">{p.account}<small>{p.currency}</small></th>
                      <td className={`r ${tone(unrealised)}`}>{signed(unrealised)}</td>
                      <td className={`r ${tone(p.realised)}`}>{signed(p.realised)}</td>
                      <td className="r">{money(p.dividends)}</td>
                      <td className="r">{money(p.fees)}</td>
                      <td className={`r strong ${tone(netPnl(p))}`}>{signed(netPnl(p))}</td>
                      <td className={`r ${tone(p.ytd)}`}>{signed(p.ytd)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="muted">Overall profit is unrealised plus realised plus dividends, less fees.</p>
        </>
      )}
    </section>
  );
}
