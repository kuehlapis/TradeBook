import type { Performance, Position, Rate } from "./api";
import { factor } from "./convert";
import { isOpen, netPnl } from "./format";

export type Point = { date: string; value: number; profit: number };

// The past in one currency, as the server worked it out.
export function convertPast(data: Performance, ccy: string, rate: Rate | null): Point[] {
  const lines = Object.entries(data.lines).map(([from, line]) => ({ ...line, by: factor(from, ccy, rate) }));
  return data.days.map((date, i) => ({
    date,
    value: lines.reduce((sum, l) => sum + l.value[i] * l.by, 0),
    profit: lines.reduce((sum, l) => sum + l.profit[i] * l.by, 0),
  }));
}

// The same, ending with the same figures as the totals.
export function join(data: Performance, positions: Position[], ccy: string, rate: Rate | null): Point[] {
  const points = convertPast(data, ccy, rate);
  const counted = positions.filter((p) => !data.missing.includes(p.symbol));
  if (!data.latest || counted.length === 0 || counted.some((p) => isOpen(p) && p.price === null)) return points;
  const latest = data.latest;
  const sum = (pick: (p: Position) => string | null) => counted.reduce((total, p) => total + Number(pick(p) ?? 0), 0);
  return [...points.filter((p) => p.date < latest), { date: latest, value: sum((p) => p.market_value), profit: sum(netPnl) }];
}

export type DayMove = { date: string; profit: number; base: number };

// What each trading day added or took away. The latest comes from the positions, so it moves with live prices.
export function byDay(data: Performance, positions: Position[], ccy: string, rate: Rate | null): DayMove[] {
  const today = positions.filter((p) => p.day !== null && p.last_day === data.latest && !data.missing.includes(p.symbol));
  const points = convertPast(data, ccy, rate);
  const days = points.map((p, i) => {
    const before = points[i - 1] ?? { value: 0, profit: 0 };
    const profit = p.profit - before.profit;
    // shortcut: a day's buys less its sells, so the percentage is slightly off on days with both; the server would have to send buys alone.
    const added = p.value - before.value - profit;
    return { date: p.date, profit, base: before.value + Math.max(0, added) };
  }).filter((d) => !data.latest || d.date < data.latest);
  if (!data.latest || today.length === 0) return days;
  const sum = (pick: (p: Position) => string | null) => today.reduce((total, p) => total + Number(pick(p) ?? 0), 0);
  return [...days, { date: data.latest, profit: sum((p) => p.day), base: sum((p) => p.day_base) }];
}
