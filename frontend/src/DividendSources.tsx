import type { Shown } from "./convert";
import { Dialog } from "./Dialog";
import { day, money, num } from "./format";
import { Logo } from "./Logo";

// Which stocks a dividend total came from, the biggest first, with every payment behind it.
export function DividendSources({ ccy, positions, dividends, onClose }: { ccy: string; positions: Shown["positions"]; dividends: Shown["dividends"]; onClose: () => void }) {
  const paid = positions.filter((p) => Number(p.dividends) !== 0).sort((a, b) => Number(b.dividends) - Number(a.dividends));
  const total = paid.reduce((sum, p) => sum + Number(p.dividends), 0);
  return (
    <Dialog title="Where your dividends come from" onClose={onClose}>
      <p>{money(total, ccy)} in total, before any tax. Each payment is the shares you held times the amount per share{paid.some((p) => p.traded !== ccy) && `, converted to ${ccy} at the latest rate`}.</p>
      <div className="scroll" tabIndex={0} role="region" aria-label="Dividends by stock">
        <table>
          <thead>
            <tr><th>Stock and ex-date</th><th className="r">Shares</th><th className="r">Per share</th><th className="r">Amount</th></tr>
          </thead>
          {paid.map((p) => {
            const payments = dividends.filter((d) => !d.upcoming && d.amount !== null && d.symbol === p.symbol && d.account === p.account);
            // Dividends recorded by hand replace the ones worked out, so those payments wouldn't add up to the total.
            const adds = Math.abs(payments.reduce((sum, d) => sum + Number(d.amount), 0) - Number(p.dividends)) < 0.005;
            return (
              <tbody key={`${p.account}/${p.symbol}`}>
                <tr>
                  <th scope="rowgroup" colSpan={3}><span className="named"><Logo symbol={p.symbol} name={p.symbol} /><a href={`#/stock/${encodeURIComponent(p.symbol)}`}>{p.symbol}</a> <span className="muted">{p.account}{!adds && ", recorded by hand"}</span></span></th>
                  <td className="r strong">{money(p.dividends)}</td>
                </tr>
                {adds && payments.map((d) => (
                  <tr key={d.ex_date}>
                    <td>{day(d.ex_date)}</td>
                    <td className="r">{num(d.shares)}</td>
                    <td className="r">{d.per_share === null ? "—" : `${d.traded} ${num(d.per_share)}`}</td>
                    <td className="r">{money(d.amount)}</td>
                  </tr>
                ))}
              </tbody>
            );
          })}
        </table>
      </div>
    </Dialog>
  );
}
