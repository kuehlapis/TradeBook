import { useEffect, useState } from "react";
import { api, type Discussion as Found } from "./api";
import { fmt } from "./format";

const count = (n: number, one: string, many: string) => `${fmt(n, { notation: "compact" })} ${n === 1 ? one : many}`;

// Public posts about one stock, and links to places that can only be read on their own site.
export function Discussion({ symbol, path }: { symbol: string; path: string }) {
  const [data, setData] = useState<Found | null>(null);
  useEffect(() => {
    let current = true;
    api<Found>(path).catch(() => ({ posts: [], failed: true })).then((found) => current && setData(found));
    return () => { current = false; };
  }, [path]);
  const ticker = symbol.replace("^", "");
  const elsewhere = [
    ...(/^[A-Z]+$/.test(symbol) ? [["Stocktwits", `https://stocktwits.com/symbol/${symbol}`]] : []), // it only knows US stocks by these symbols
    ["Reddit", `https://www.reddit.com/search/?${new URLSearchParams({ q: `${ticker} stock`, sort: "new" })}`],
    ["Bluesky", `https://bsky.app/search?${new URLSearchParams({ q: `$${ticker}` })}`],
  ];
  return (
    <section>
      <h2>What people are saying</h2>
      {!data ? <p className="muted" role="status">Looking for posts…</p>
        : data.posts.length === 0 ? <p className="muted">{data.failed ? "Couldn’t load posts right now. Try again in a few minutes." : "No recent posts about this one on Bluesky."}</p>
        : (
          <ul className="card posts">
            {data.posts.map((p) => (
              <li key={p.url}>
                <p className="muted"><strong>{p.author}</strong> @{p.handle}</p>
                <p className="said">{p.text}</p>
                <p className="muted">{new Date(p.at).toLocaleDateString(undefined, { dateStyle: "medium" })}, {count(p.likes, "like", "likes")}, {count(p.replies, "reply", "replies")} <a className="more" href={p.url} target="_blank" rel="noopener noreferrer">Read on Bluesky</a></p>
              </li>
            ))}
          </ul>
        )}
      <p className="elsewhere">More discussion on {elsewhere.map(([name, url]) => <a key={name} className="more" href={url} target="_blank" rel="noopener noreferrer">{name}</a>)}</p>
      <p className="muted note">These are strangers’ opinions, not checked by TradeBook and not financial advice. Some may be trying to push the price.</p>
    </section>
  );
}
