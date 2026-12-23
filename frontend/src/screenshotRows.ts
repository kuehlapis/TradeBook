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

export function toRow(t: ReadTrade, id: number): Row {
  const when = t.at ? toLocal(new Date(t.at)) : t.date ? `${t.date}T${t.time ?? "12:00"}` : "";
  const shown = t.at && t.time && when !== `${t.date}T${t.time}` ? `${t.date} ${t.time}, ${t.zone!.split("/").pop()!.replaceAll("_", " ")} time` : "";
  return { id, kind: "trade", include: false, timed: Boolean(t.date && t.time), again: false, symbol: t.symbol ?? "", side: t.side ?? "", quantity: t.quantity ?? "", price: t.price ?? "", fee: t.fee ?? "0", currency: currencyOf(t), when, total: t.amount ?? "", shown };
}

// A holding is saved as one purchase at its average cost, so it has no fee or time of its own.
export const toPosition = (p: ReadPosition, id: number): Row => ({ id, kind: "position", include: false, timed: false, again: false, symbol: p.symbol ?? "", side: "BUY", quantity: p.quantity ?? "", price: p.average_cost ?? "", fee: "0", currency: currencyOf(p), when: "", total: p.total_cost ?? "", shown: "" });
