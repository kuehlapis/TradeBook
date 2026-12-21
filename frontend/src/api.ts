import { useEffect, useState } from "react";
// Money arrives as strings (exact Decimals from the API). Convert to Number only for display.
export type Position = {
  account: string; symbol: string; currency: string; quantity: string;
  average_cost: string | null; price: string | null; market_value: string | null;
  realised: string; unrealised: string | null; fees: string; dividends: string; net_pnl: string | null;
  last_ex_date: string | null; cost: string; day: string | null; day_base: string | null; ytd: string | null;
};
export type Dividend = {
  account: string; symbol: string; currency: string; ex_date: string; pay_date: string | null;
  per_share: string | null; shares: string; amount: string | null; upcoming: boolean; guessed: boolean;
};
export type TradeRow = {
  id: string; ts: string; account: string; symbol: string; side: "BUY" | "SELL";
  quantity: string; price: string; fee: string; currency: string; notes: string;
};
export type Entry = { id: number; created_at: string; symbol: string; trade_id: string | null; note: string };
// What the screenshot reader found. null = it could not tell.
export type ReadTrade = Record<"symbol" | "quantity" | "price" | "amount" | "fee" | "currency" | "date" | "time" | "zone" | "at", string | null> & { side: "BUY" | "SELL" | null };
export type ReadPosition = Record<"symbol" | "quantity" | "average_cost" | "total_cost" | "currency", string | null>;
export type ReadScreenshot = { broker: string | null; trades: ReadTrade[]; positions: ReadPosition[]; problems: string[] };
// Index levels are plain numbers: they are only drawn, never used for money.
export type Index = { symbol: string; name: string; points: { date: string; close: number }[] };
export type Candle = { time: number; open: number; high: number; low: number; close: number; volume: number };
export type Story = { title: string; source: string; url: string; published: string; image: string | null; symbols: string[] };
export type Market = { indices: Index[]; news: Story[] };
export type Watchlist = { symbols: string[]; held: string[]; indices: Index[] }; // held: what they own, on the list or not
export type NewsFeed = { tracked: { symbol: string; name: string }[]; news: Story[] };
// `at` is the exchange's own date and time; `days` counts from today, below zero for the past.
export type Report = { at: string; days: number; expected: number | null; actual: number; surprise: number | null };
export type NextReport = { at: string; days: number; expected: number | null; estimated: boolean };
export type Earnings = { next: NextReport | null; past: Report[]; quarters: { ended: string; revenue: number | null; profit: number | null }[]; currency: string | null; failed: boolean };
export type EarningsRow = { symbol: string; name: string; held: boolean; next: NextReport | null; last: Report | null; failed: boolean };
export type Discussion = { posts: { author: string; handle: string; text: string; at: string; likes: number; replies: number; url: string }[]; failed: boolean };
export type User = { id: number; email: string; name: string; is_admin: boolean; must_change_password: boolean };

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: init?.body instanceof FormData ? init.headers : { "Content-Type": "application/json" }, // the browser labels a form itself
    credentials: "same-origin",
  }).catch(() => { throw new Error("Can’t reach TradeBook. Check your connection and try again."); });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = Array.isArray(body.detail) ? body.detail.map((d: { msg: string }) => d.msg).join("; ") : body.detail;
    throw new ApiError(res.status, detail ?? res.statusText);
  }
  return res.json() as Promise<T>;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// Runs load every ms while the tab is in view, and at once when the person comes back to it.
export function useEvery(load: () => unknown, ms: number) {
  useEffect(() => {
    const tick = () => { if (!document.hidden) load(); };
    const id = setInterval(tick, ms);
    document.addEventListener("visibilitychange", tick);
    return () => { clearInterval(id); document.removeEventListener("visibilitychange", tick); };
  }, [load, ms]);
}

// Prices pushed by the server as they change. Reconnects by itself if the connection drops.
export function useLive(symbols: string[]): Record<string, number> {
  const [live, setLive] = useState<Record<string, number>>({});
  const key = [...new Set(symbols)].sort().slice(0, 60).join(",");
  useEffect(() => {
    if (!key) return;
    let socket: WebSocket;
    let retry = 0;
    let stopped = false;
    const open = () => {
      socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live?symbols=${encodeURIComponent(key)}`);
      socket.onmessage = (e) => {
        const { symbol, price } = JSON.parse(e.data) as { symbol: string; price: number };
        setLive((old) => (old[symbol] === price ? old : { ...old, [symbol]: price }));
      };
      socket.onclose = () => { if (!stopped) retry = window.setTimeout(open, 5000); };
    };
    open();
    return () => { stopped = true; clearTimeout(retry); socket.close(); };
  }, [key]);
  return live;
}

// The index with its latest close replaced by the live price, so the row, colour and day change all follow it.
export function withLive(index: Index, live: Record<string, number>): Index {
  const price = live[index.symbol];
  const last = index.points.length - 1;
  if (price === undefined || last < 0) return index;
  return { ...index, points: [...index.points.slice(0, last), { ...index.points[last], close: price }] };
}
