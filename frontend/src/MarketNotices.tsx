import { useState } from "react";
import { api, useLoad, type Closure, type MarketEvents } from "./api";

const REFRESH_MS = 15 * 60_000;
const STORE = "closed-notices";

function read(): string[] {
  try {
    return JSON.parse(localStorage.getItem(STORE) ?? "[]");
  } catch {
    return []; // storage is off, or holds something else
  }
}

// A market's date has no time zone here, so it is read and written as UTC.
const onDay = (date: string) => new Date(date).toLocaleDateString(undefined, { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" });
const atTime = (at: string) => new Date(at).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });

function describe(c: Closure) {
  const when = c.today ? `today, ${onDay(c.date)}` : `on ${onDay(c.date)}`;
  return c.early
    ? `The ${c.market} stock market closes early ${when}: at ${atTime(c.early)} your time, for ${c.name}.`
    : `The ${c.market} stock market is closed ${when}, for ${c.name}. It opens again on ${onDay(c.reopens!)}.`;
}

// Market holidays and important economic news, at the top of every page until closed.
export function MarketNotices() {
  const { data } = useLoad("events", () => api<MarketEvents>("/events"), REFRESH_MS); // extra to the page, so a failure stays quiet
  const [closed, setClosed] = useState(read);
  if (!data) return null;

  const notices = [
    // `today` is part of the id: a holiday closed the day before shows once more on the day.
    ...data.closures.map((c) => ({ id: `${c.market} ${c.date} ${c.today}`, body: <p>{describe(c)}</p> })),
    ...data.news.map((n) => ({
      id: `${n.title} ${n.at}`,
      body: <p><strong>{n.title}</strong> (US), {atTime(n.at)} your time.{n.forecast && ` Forecast ${n.forecast}.`}{n.previous && ` Previous ${n.previous}.`} <span className="muted">Often moves share prices. From ForexFactory.</span></p>,
    })),
  ].filter((n) => !closed.includes(n.id));

  function close(id: string) {
    const next = [...closed, id].slice(-50); // old ones never come back, so they can be forgotten
    setClosed(next);
    try {
      localStorage.setItem(STORE, JSON.stringify(next));
    } catch { /* storage is off: it stays closed until the page is loaded again */ }
  }

  return (
    <ul className="market-notices" aria-label="Market notices" role="status">
      {notices.map((n) => (
        <li key={n.id}>{n.body}<button type="button" className="link" aria-label="Close this notice" onClick={() => close(n.id)}>Close</button></li>
      ))}
    </ul>
  );
}
