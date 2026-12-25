import type { ReadPosition, ReadTrade } from "./api";
import { toLocal } from "./format";

export type Row = { id: number; kind: "trade" | "position"; include: boolean; timed: boolean; again: boolean; symbol: string; side: string; quantity: string; price: string; fee: string; currency: string; when: string; total: string; shown: string };

export const CURRENCIES = ["USD", "SGD"];
// USD unless the file says otherwise. Singapore listings are priced in SGD, as in TradeForm.
const currencyOf = (r: { currency: string | null; symbol: string | null }) => r.currency ?? (r.symbol?.toUpperCase().endsWith(".SI") ? "SGD" : "USD");

// The same check as in screenshots.py, kept up to date while the user corrects a line.
export function wrongSum({ quantity, price, total }: Row) {
  if (!quantity || !price || !total) return null;
  const sum = Number(quantity) * Number(price);
  const rounding = (Number(quantity) * 10 ** -(price.split(".")[1]?.length ?? 0)) / 2;
  return Math.abs(sum - Number(total)) > rounding + Number(total) / 100 ? sum : null;
}

const amount = (v: string) => /^\d{1,12}(\.\d{1,8})?$/.test(v.trim()); // what the API accepts

// The boxes of a trade that are empty or can't be right. It isn't saved until they are filled in.
export function missing(r: Row): string[] {
  return [
    !/^[A-Za-z0-9.\-^=]{1,20}$/.test(r.symbol.trim()) && "symbol",
    !r.side && "side",
    !(amount(r.quantity) && Number(r.quantity) > 0) && "quantity",
    !amount(r.price) && "price",
    !amount(r.fee || "0") && "fee",
    !r.currency && "currency",
    Number.isNaN(Date.parse(r.when)) && "date",
  ].filter((v) => v !== false);
}

// The date and time as the file has them, to compare with it: a New York trade can be a day, or a month, later in Singapore.
export const inFile = (r: Row) => (r.shown ? r.shown.slice(0, 16).replace(" ", "T") : r.when);
export const monthOf = (r: Row) => inFile(r).slice(0, 7);

export type Month = { key: string; count: number; totals: { currency: string; bought: number; sold: number }[] };

// To compare with the broker's statement, so every trade in the file counts, whatever becomes of it.
export function byMonth(rows: Row[]): Month[] {
  const months = new Map<string, Month>();
  for (const r of rows) {
    const key = monthOf(r);
    let month = months.get(key);
    if (!month) months.set(key, (month = { key, count: 0, totals: [] }));
    month.count++;
    let total = month.totals.find((t) => t.currency === r.currency);
    if (!total) month.totals.push((total = { currency: r.currency, bought: 0, sold: 0 }));
    const value = Number(r.quantity) * Number(r.price) || 0;
    if (r.side === "SELL") total.sold += value;
    else if (r.side === "BUY") total.bought += value;
  }
  return [...months.values()].sort((a, b) => a.key.localeCompare(b.key));
}

export function toRow(t: ReadTrade, id: number): Row {
  const when = t.at ? toLocal(new Date(t.at)) : t.date ? `${t.date}T${t.time ?? "12:00"}` : "";
  const shown = t.at && t.time && when !== `${t.date}T${t.time}` ? `${t.date} ${t.time}, ${t.zone!.split("/").pop()!.replaceAll("_", " ")} time` : "";
  return { id, kind: "trade", include: false, timed: Boolean(t.date && t.time), again: false, symbol: t.symbol ?? "", side: t.side ?? "", quantity: t.quantity ?? "", price: t.price ?? "", fee: t.fee ?? "0", currency: currencyOf(t), when, total: t.amount ?? "", shown };
}

// A holding is saved as one purchase at its average cost, so it has no fee or time of its own.
export const toPosition = (p: ReadPosition, id: number): Row => ({ id, kind: "position", include: false, timed: false, again: false, symbol: p.symbol ?? "", side: "BUY", quantity: p.quantity ?? "", price: p.average_cost ?? "", fee: "0", currency: currencyOf(p), when: "", total: p.total_cost ?? "", shown: "" });
