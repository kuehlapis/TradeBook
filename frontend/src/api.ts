// Money arrives as strings (exact Decimals from the API). Convert to Number only for display.
export type Position = {
  account: string; symbol: string; currency: string; quantity: string;
  average_cost: string | null; price: string | null; market_value: string | null;
  realised: string; unrealised: string | null; fees: string; dividends: string; net_pnl: string | null;
};
export type TradeRow = {
  id: string; ts: string; account: string; symbol: string; side: "BUY" | "SELL";
  quantity: string; price: string; fee: string; currency: string; notes: string;
};
export type User = { id: number; email: string; name: string; is_admin: boolean; must_change_password: boolean };

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json" },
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
