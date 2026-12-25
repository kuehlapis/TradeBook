import type { TradeRow } from "./api";

// `timed`: the screenshot shows the time, or the user typed it. Otherwise only the date can be compared.
export type Line = { id: number; symbol: string; side: string; quantity: string; price: string; when: string; timed: boolean };
export type Match = { sure: boolean; note: string };

const EXCHANGES: Record<string, string> = { "": "America/New_York", SI: "Asia/Singapore", HK: "Asia/Hong_Kong" }; // as in screenshots.py
const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();
// The trading day at the exchange: one New York session covers two dates in Singapore.
const day = (at: Date, symbol: string) => at.toLocaleDateString("en-CA", { timeZone: EXCHANGES[symbol.trim().toUpperCase().split(".")[1] ?? ""] });
const minute = (at: Date) => Math.floor(at.getTime() / 60_000);
const places = (v: string) => v.split(".")[1]?.length ?? 0;
// One broker screen shows 0.50 where another shows 0.4951: compare as many decimals as both have.
const samePrice = (a: string, b: string) => Math.abs(Number(a) - Number(b)) <= 0.5 * 10 ** -Math.min(places(a), places(b)) + 1e-9 && (Number(a) === Number(b) || Math.min(places(a), places(b)) >= 2);

const about = (o: TradeRow) => `${Number(o.quantity)} at ${Number(o.price)} on ${new Date(o.ts).toLocaleDateString(undefined, { dateStyle: "medium" })}, ${o.account}`;

// Where the file doesn’t name its broker: the one whose logged trades it repeats, so a second upload of it is recognised.
export function likelyBroker(lines: Line[], logged: TradeRow[]): string {
  const repeats = (account: string) => [...findDuplicates(lines, logged, account).values()].filter((m) => m.sure).length;
  const [best] = [...new Set(logged.map((o) => o.account))].map((account) => ({ account, count: repeats(account) })).sort((a, b) => b.count - a.count);
  return best?.count ? best.account : "";
}

// Which screenshot lines are trades the user already has. Each logged trade answers for one line only, so two equal purchases stay two.
export function findDuplicates(lines: Line[], logged: TradeRow[], broker: string): Map<number, Match> {
  const found = new Map<number, Match>();
  const used = new Set<string>();
  const openings = logged.filter((o) => o.notes === "Opening position");
  const trades = logged.filter((o) => o.notes !== "Opening position");
  const dated = lines.filter((l) => l.symbol.trim() && l.when);
  const group = (o: { symbol: string; side: string }) => `${o.symbol.trim().toLowerCase()} ${o.side}`;
  const candidates = new Map<string, TradeRow[]>(); // a year of lines against years of trades is slow one by one
  for (const o of trades) {
    const some = candidates.get(group(o));
    if (some) some.push(o);
    else candidates.set(group(o), [o]);
  }

  const pair = (sure: boolean, note: (o: TradeRow) => string, test: (l: Line, o: TradeRow, at: Date, was: Date) => boolean) => {
    for (const l of dated) {
      if (found.has(l.id)) continue;
      const at = new Date(l.when);
      const match = candidates.get(group(l))?.find((o) => !used.has(o.id) && test(l, o, at, new Date(o.ts)));
      if (match) {
        used.add(match.id);
        found.set(l.id, { sure, note: note(match) });
      }
    }
  };
  const equal = (l: Line, o: TradeRow) => Number(l.quantity) === Number(o.quantity) && samePrice(l.price, o.price);
  const already = (o: TradeRow) => `Already logged: ${about(o)}.`;
  pair(true, already, (l, o, at, was) => l.timed && equal(l, o) && same(o.account, broker) && minute(at) === minute(was));
  pair(true, already, (l, o, at, was) => !l.timed && equal(l, o) && same(o.account, broker) && day(at, l.symbol) === day(was, l.symbol));
  pair(false, (o) => `This may be a trade you already logged: ${about(o)}.`, (l, o, at, was) =>
    (equal(l, o) && day(at, l.symbol) === day(was, l.symbol)) || (l.timed && same(o.account, broker) && minute(at) === minute(was)));

  for (const l of dated) {
    if (found.has(l.id)) continue;
    const opening = openings.find((o) => same(o.symbol, l.symbol) && same(o.account, broker));
    const twin = dated.find((x) => x.id < l.id && same(x.symbol, l.symbol) && x.side === l.side && Number(x.quantity) === Number(l.quantity) && Number(x.price) === Number(l.price) && x.when === l.when);
    if (opening) {
      const before = new Date(l.when) < new Date(opening.ts);
      found.set(l.id, { sure: before, note: before ? `Your ${opening.symbol} holding at ${opening.account} already includes trades from before ${new Date(opening.ts).toLocaleDateString(undefined, { dateStyle: "medium" })}.` : `You added ${opening.symbol} at ${opening.account} as a holding. Leave this unticked if that already includes this trade.` });
    } else if (twin) found.set(l.id, { sure: false, note: "The same as another line here. Tick both only if you really made this trade twice." });
  }
  return found;
}
