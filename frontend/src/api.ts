// Money arrives as strings (exact Decimals from the API). Convert to Number only for display.
export type Position = {
  account: string; symbol: string; currency: string; quantity: string;
  average_cost: string | null; price: string | null; market_value: string | null;
  realised: string; unrealised: string | null; fees: string; dividends: string; net_pnl: string | null;
  cost: string; day: string | null; day_base: string | null; ytd: string | null;
};
export type Dividend = {
  account: string; symbol: string; currency: string; ex_date: string; pay_date: string | null;
  per_share: string | null; shares: string; amount: string | null; upcoming: boolean;
};
export type TradeRow = {
  id: string; ts: string; account: string; symbol: string; side: "BUY" | "SELL";
  quantity: string; price: string; fee: string; currency: string; notes: string;
};
export type Entry = { id: number; created_at: string; symbol: string; trade_id: string | null; note: string };
// What the screenshot reader found. null = it could not tell.
export type ReadTrade = Record<"symbol" | "quantity" | "price" | "fee" | "currency" | "date" | "time", string | null> & { side: "BUY" | "SELL" | null };
export type ReadScreenshot = { broker: string | null; trades: ReadTrade[] };
// Index levels are plain numbers: they are only drawn, never used for money.
export type Index = { symbol: string; name: string; points: { date: string; close: number }[] };
export type Candle = { time: number; open: number; high: number; low: number; close: number; volume: number };
export type Story = { title: string; source: string; url: string; published: string; image: string | null; symbol: string };
export type Market = { indices: Index[]; news: Story[] };
export type Watchlist = { symbols: string[]; held: string[]; indices: Index[]; news: Story[] }; // the last two cover held and starred
export type User = { id: number; email: string; name: string; is_admin: boolean; must_change_password: boolean };

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: init?.body instanceof FormData ? undefined : { "Content-Type": "application/json" }, // the browser labels a form itself
    credentials: "same-origin",
  });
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
