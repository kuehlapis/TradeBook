import type { Dividend, Position, Rate } from "./api";

export const CURRENCIES = ["USD", "SGD"] as const;
export type Currency = (typeof CURRENCIES)[number];
// The currency the stock trades in, for its price per share. Every other amount is in `currency`.
type Traded = { traded: string };

// What one unit of `from` is worth in `to`.
export const factor = (from: string, to: string, rate: Rate | null) => (from === to || !rate ? 1 : to === "SGD" ? Number(rate.usd_sgd) : 1 / Number(rate.usd_sgd));

const times = <T extends string | null>(v: T, by: number) => (v === null || by === 1 ? v : String(Number(v) * by)) as T;

export function convertPosition(p: Position, to: string, rate: Rate | null): Position & Traded {
  const by = factor(p.currency, to, rate);
  return {
    ...p, currency: to, traded: p.currency,
    market_value: times(p.market_value, by), cost: times(p.cost, by), realised: times(p.realised, by), unrealised: times(p.unrealised, by),
    fees: times(p.fees, by), dividends: times(p.dividends, by), net_pnl: times(p.net_pnl, by),
    day: times(p.day, by), day_base: times(p.day_base, by), ytd: times(p.ytd, by),
  };
}

export const convertDividend = (d: Dividend, to: string, rate: Rate | null): Dividend & Traded =>
  ({ ...d, currency: to, traded: d.currency, amount: times(d.amount, factor(d.currency, to, rate)) });

export type Shown = { positions: ReturnType<typeof convertPosition>[]; dividends: ReturnType<typeof convertDividend>[] };
