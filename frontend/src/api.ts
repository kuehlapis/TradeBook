import { useCallback, useState, useSyncExternalStore } from "react";
// Money arrives as strings (exact Decimals from the API). Convert to Number only for display.
export type Position = {
  account: string; symbol: string; currency: string; quantity: string;
  average_cost: string | null; price: string | null; market_value: string | null;
  realised: string; unrealised: string | null; fees: string; dividends: string; net_pnl: string | null;
  last_day: string | null; last_ex_date: string | null; cost: string; day: string | null; day_base: string | null; ytd: string | null;
};
export type Dividend = {
  account: string; symbol: string; currency: string; ex_date: string; pay_date: string | null;
  per_share: string | null; shares: string; amount: string | null; upcoming: boolean; guessed: boolean;
};
export type TradeRow = {
  id: string; ts: string; account: string; symbol: string; side: "BUY" | "SELL";
  quantity: string; price: string; fee: string; currency: string; notes: string;
};
// as_of: set when the latest rate couldn't be loaded, so this is an older one.
export type Rate = { usd_sgd: string; as_of: string | null };
export type Portfolio = { positions: Position[]; dividends: Dividend[]; trades: TradeRow[]; rate: Rate | null };
// One number per day, or per moment of the latest day, for each currency. Only drawn, so plain numbers.
// What one stock did on one day, in the currency it trades in. base: the money at work that day.
export type Move = { symbol: string; currency: string; value: number; profit: number; base: number };
export type Performance = { days: string[]; lines: Record<string, { value: number[]; profit: number[] }>; latest: string | null; missing: string[] };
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
// date and reopens are days at the exchange. early: when it shuts, if it does open that day.
export type Closure = { market: string; date: string; today: boolean; name: string; early: string | null; reopens: string | null };
export type MarketEvents = { closures: Closure[]; news: { title: string; at: string; forecast: string; previous: string }[] };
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

class Loader<T> {
  private state: { data: T | null; error: string } = { data: null, error: "" };
  private notify = () => {};
  private asked = 0;
  private shown = 0; // the newest request already answered, so a slower, older answer can't replace it
  constructor(public load: () => Promise<T>) {}

  get = () => this.state;
  reload = () => {
    return this.ask(true); // an error stays up until an answer replaces it, or it would flicker with every live price
  };
  start(notify: () => void, every: number, loud: boolean) {
    this.notify = notify;
    if (this.state.error) this.set({ ...this.state, error: "" });
    this.reload();
    const tick = () => { if (!document.hidden) this.ask(loud); };
    const id = every ? setInterval(tick, every) : undefined;
    if (every) document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", tick);
      this.notify = () => {};
      this.shown = this.asked; // answers still on their way are no longer wanted
    };
  }
  private set(state: { data: T | null; error: string }) {
    this.state = state;
    this.notify();
  }
  private async ask(loud: boolean) {
    const mine = ++this.asked;
    const answer = await this.load().then((data) => ({ data, error: "" }), (e: Error) => (loud ? { data: this.state.data, error: e.message } : null));
    if (!answer || mine <= this.shown) return;
    this.shown = mine;
    this.set(answer);
  }
}

// Loads when the component appears and when `key` changes (null: not at all), keeping the old data meanwhile.
// every: again after so many ms while the tab is in view, and when the person comes back to it. If that fails it keeps what it has, and only says so if `loud`.
export function useLoad<T>(key: string | null, load: () => Promise<T>, every = 0, loud = false) {
  const [loader] = useState(() => new Loader(load));
  loader.load = load;
  const subscribe = useCallback((notify: () => void) => (key === null ? () => {} : loader.start(notify, every, loud)), [loader, key, every, loud]);
  return { ...useSyncExternalStore(subscribe, loader.get), reload: loader.reload };
}

export type Loaded<T> = { data: T | null; error: string; reload: () => Promise<void> };

// Prices pushed by the server as they change. Reconnects by itself if the connection drops.
export function useLive(symbols: string[], onPrice?: () => void): Record<string, number> {
  const [live] = useState(() => ({ prices: {} as Record<string, number>, onPrice }));
  live.onPrice = onPrice;
  const key = [...new Set(symbols)].sort().slice(0, 60).join(",");
  const subscribe = useCallback((notify: () => void) => {
    if (!key) return () => {};
    let socket: WebSocket;
    let retry = 0;
    let stopped = false;
    const open = () => {
      socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/live?symbols=${encodeURIComponent(key)}`);
      socket.onmessage = (e) => {
        const { symbol, price } = JSON.parse(e.data) as { symbol: string; price: number };
        if (stopped || live.prices[symbol] === price) return;
        live.prices = { ...live.prices, [symbol]: price };
        notify();
        live.onPrice?.();
      };
      socket.onclose = () => { if (!stopped) retry = window.setTimeout(open, 5000); };
    };
    open();
    return () => { stopped = true; clearTimeout(retry); socket.close(); };
  }, [live, key]);
  return useSyncExternalStore(subscribe, () => live.prices);
}

// The index with its latest close replaced by the live price, so the row, colour and day change all follow it.
export function withLive(index: Index, live: Record<string, number>): Index {
  const price = live[index.symbol];
  const last = index.points.length - 1;
  if (price === undefined || last < 0) return index;
  return { ...index, points: [...index.points.slice(0, last), { ...index.points[last], close: price }] };
}
