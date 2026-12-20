import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Index, type Market as MarketData, type Story, type Watchlist } from "./api";
// Photo: "Pink mountain sunset" by Simon Berger, CC0 (no credit required).
// https://commons.wikimedia.org/wiki/File:Altmünster_-_Pink_mountain_sunset.jpg
import dusk from "./assets/dusk.jpg";
import { fmt, signed, tone } from "./format";


const RANGES = { "1M": 1, "3M": 3, "1Y": 12 } as const;
type Range = keyof typeof RANGES;

export const level = (v: number) => fmt(v, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
// A rising VIX means more worry, not a gain, so its change gets no profit or loss colour.
export const isVix = (index: Index) => index.symbol === "^VIX";
export const changeTone = (index: Index, change: number) => (isVix(index) ? "" : tone(change));
const percent = (from: number, to: number) => (to / from - 1) * 100;
// Dates are calendar days, so read them as UTC or they can shift by one in some time zones.
const day = (iso: string, options: Intl.DateTimeFormatOptions) => new Date(iso).toLocaleDateString(undefined, { timeZone: "UTC", ...options });

function inRange(index: Index, range: Range) {
  const from = new Date(index.points[index.points.length - 1].date);
  from.setUTCMonth(from.getUTCMonth() - RANGES[range]);
  const points = index.points.filter((p) => new Date(p.date) >= from);
  return points.length > 1 ? points : index.points;
}

const link = (symbol: string) => `#/market/${encodeURIComponent(symbol)}`;

function Failed({ error, retry }: { error: string; retry: () => void }) {
  return (
    <div className="state" role="alert">
      <p className="error">Couldn’t load the markets: {error}</p>
      <button className="secondary" onClick={retry}>Try again</button>
    </div>
  );
}
const loading = <div className="skeleton" role="status" aria-label="Loading markets and news"><span /><span /><span /></div>;
const noPrices = <p>Market prices aren’t available right now. Please check back in a few minutes.</p>;

// The public home page: the photograph, the intro and the market beside it.
export function Home({ intro }: { intro: React.ReactNode }) {
  const [data, setData] = useState<MarketData | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    setError("");
    api<MarketData>("/market").then(setData).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  return (
    <main>
      <section className="hero">
        <img className="photo" src={dusk} alt="" />
        <div className="scrim" />
        <div className="wrap">
          <div className="intro">{intro}</div>
          <div className="card">
            {error ? <Failed error={error} retry={load} /> : data ? <Indices indices={data.indices} /> : loading}
          </div>
        </div>
      </section>
      <div className="wrap below">
        {data && <News news={data.news} />}
      </div>
    </main>
  );
}

// The page people land on after signing in: the stocks they hold or starred and news about those, then the ones everyone sees.
export function Markets() {
  const [data, setData] = useState<MarketData | null>(null);
  const [starred, setStarred] = useState<string[]>([]);
  const [feed, setFeed] = useState<Watchlist | null>(null);
  const [error, setError] = useState("");
  const [starError, setStarError] = useState("");

  const load = useCallback(() => {
    setError("");
    Promise.all([api<MarketData>("/market"), api<Watchlist>("/watchlist")])
      .then(([market, own]) => { setStarred(own.symbols); setFeed(own); setData(market); })
      .catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  async function toggleStar(symbol: string) {
    const on = !starred.includes(symbol);
    setStarError("");
    try {
      await api(`/watchlist/${encodeURIComponent(symbol)}`, { method: on ? "PUT" : "DELETE" });
      setStarred((now) => (on ? [...now, symbol] : now.filter((s) => s !== symbol)));
      load(); // prices and news for the new list
    } catch (e) {
      setStarError((e as Error).message);
    }
  }

  if (error || !data || !feed) return <><h1>Markets</h1>{error ? <Failed error={error} retry={load} /> : loading}</>;
  const vix = data.indices.find(isVix);
  const listed = data.indices.filter((i) => !isVix(i));
  const known = [...feed.indices, ...listed.filter((i) => !feed.indices.some((f) => f.symbol === i.symbol))];
  const own = known.filter((i) => !isVix(i) && (feed.held.includes(i.symbol) || starred.includes(i.symbol)));
  const added = own.filter((i) => starred.includes(i.symbol) && !listed.some((l) => l.symbol === i.symbol));
  const markets = [...added, ...listed];
  const news = own.length > 0 && feed.news.length > 0 ? <News news={feed.news} title="News about your stocks" /> : <News news={data.news} />;
  return (
    <>
      <h1>Markets</h1>
      <FindMarket starred={starred} onAdd={toggleStar} />
      {starError && <p className="error" role="alert">Couldn’t save that star: {starError}</p>}
      {vix && <section><MoodFlag vix={vix} /></section>}
      {own.length > 0 && (
        <section>
          <div className="section-head"><h2>Your stocks</h2><span className="muted">The ones you hold or starred</span></div>
          <ul className="tiles card">
            {own.map((i) => (
              <li key={i.symbol}>
                <a href={feed.held.includes(i.symbol) ? `#/stock/${encodeURIComponent(i.symbol)}` : link(i.symbol)}>
                  <span className="muted">{i.name}</span>
                  <strong>{level(i.points[i.points.length - 1].close)}</strong>
                  <span className={tone(dayChange(i))}>{signed(dayChange(i))}%</span>
                  <Sparkline index={i} />
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
      {own.length > 0 && news}
      <section>
        <div className="section-head">
          <h2>{added.length > 0 ? "US stocks and ones you added" : "US stocks"}</h2>
          <span className="muted">The largest US companies and the Nasdaq. Star one to keep it at the top.</span>
        </div>
        {markets.length === 0 ? noPrices : <div className="card">
          <ul className="indices">
            {markets.map((i) => (
              <li key={i.symbol}>
                <a className="row" href={link(i.symbol)}><RowCells index={i} /></a>
                <button className="star" aria-pressed={starred.includes(i.symbol)} aria-label={`Star ${i.name}`} onClick={() => toggleStar(i.symbol)}>
                  <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3l-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z" /></svg>
                </button>
              </li>
            ))}
          </ul>
          {sparkNote}
        </div>}
      </section>
      {own.length === 0 && news}
    </>
  );
}

const sparkNote = <p className="muted">Small charts show the last month. Colours and changes are for the latest trading day.</p>;

function RowCells({ index }: { index: Index }) {
  const change = dayChange(index);
  return (
    <>
      <span>{index.name}{!index.symbol.startsWith("^") && <span className="muted"> {index.symbol}</span>}</span>
      <Sparkline index={index} />
      <span>{level(index.points[index.points.length - 1].close)}</span>
      <span className={tone(change)}>{signed(change)}%</span>
    </>
  );
}

// The latest trading day against the one before it: this sets the colour of the chart.
export const dayChange = (index: Index, i = index.points.length - 1) => (i > 0 ? percent(index.points[i - 1].close, index.points[i].close) : null);

// The last month at a glance. Decorative: the level and change beside it say the same in text.
function Sparkline({ index }: { index: Index }) {
  const closes = inRange(index, "1M").map((p) => p.close);
  const low = Math.min(...closes);
  const spread = Math.max(...closes) - low || 1;
  const points = closes.map((c, i) => `${(i / (closes.length - 1)) * 100},${30 - ((c - low) / spread) * 28}`).join(" ");
  return (
    <svg className={`spark ${changeTone(index, dayChange(index) ?? 0)}`} viewBox="0 0 100 32" preserveAspectRatio="none" aria-hidden="true">
      <polyline points={points} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

// Common rules of thumb for the VIX, not official levels.
const mood = (vix: number) => (vix < 15 ? "Calm" : vix < 25 ? "Normal" : vix < 35 ? "Nervous" : "Fearful");

function MoodFlag({ vix }: { vix: Index }) {
  const value = vix.points[vix.points.length - 1].close;
  return (
    <a className={`mood ${mood(value).toLowerCase()}`} href={link(vix.symbol)}>
      <svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true"><path d="M5 22V3h14l-3.5 5L19 13H7v9z" /></svg>
      <span>Market mood: <strong>{mood(value)}</strong></span>
      <span>VIX {level(value)}</span>
    </a>
  );
}

export const VixNote = () => (
  <p className="muted">The VIX shows how much investors expect the S&amp;P 500 to swing over the next 30 days. As a rule of thumb, under 15 is calm, 15 to 25 is normal, 25 to 35 is nervous, and 35 or more is fearful.</p>
);

function FindMarket({ starred, onAdd }: { starred: string[]; onAdd: (symbol: string) => void }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<{ symbol: string; name: string }[] | null>(null);
  const [status, setStatus] = useState("");
  async function search(e: React.FormEvent) {
    e.preventDefault();
    setStatus("Searching…");
    setFound(null);
    try {
      const rows = await api<{ symbol: string; name: string }[]>(`/search?q=${encodeURIComponent(text.trim())}`);
      setFound(rows);
      setStatus(rows.length ? "" : "Nothing found. Try a shorter name or the Yahoo symbol, such as TSLA or ^STI.");
    } catch (err) {
      setStatus((err as Error).message);
    }
  }
  return (
    <div className="find">
      <form onSubmit={search}>
        <label>Find a stock or market<input required minLength={2} maxLength={40} value={text} onChange={(e) => setText(e.target.value)} placeholder="Tesla" /></label>
        <button type="submit" className="secondary">Search</button>
      </form>
      <p role="status">{status}</p>
      {found && found.length > 0 && (
        <ul className="indices">
          {found.map((f) => (
            <li key={f.symbol}>
              <span>{f.name} <span className="muted">{f.symbol}</span></span>
              <button type="button" className="secondary" disabled={starred.includes(f.symbol)} onClick={() => onAdd(f.symbol)}>{starred.includes(f.symbol) ? "Added" : "Add"}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Indices({ indices }: { indices: Index[] }) {
  const [symbol, setSymbol] = useState("");
  const [range, setRange] = useState<Range>("3M");
  const vix = indices.find(isVix);
  const markets = indices.filter((i) => !isVix(i));
  const selected = markets.find((i) => i.symbol === symbol) ?? markets[0];
  if (!selected) return noPrices;
  return (
    <>
      {vix && <MoodFlag vix={vix} />}
      <div className="market-head">
        <h2><a href={link(selected.symbol)}>{selected.name}</a></h2>
        <div className="ranges" role="group" aria-label="Time range">
          {(Object.keys(RANGES) as Range[]).map((r) => (
            <button key={r} className="range" aria-pressed={r === range} onClick={() => setRange(r)}>{r}</button>
          ))}
        </div>
      </div>
      <Chart key={`${selected.symbol}${range}`} index={selected} range={range} />
      <ul className="indices">
        {markets.map((i) => (
          <li key={i.symbol}>
            <button className="row" aria-pressed={i === selected} onClick={() => setSymbol(i.symbol)}><RowCells index={i} /></button>
          </li>
        ))}
      </ul>
      {sparkNote}
      <p><a className="more" href={link(selected.symbol)}>Open the full {selected.name} chart</a></p>
    </>
  );
}

function News({ news, title }: { news: Story[]; title?: string }) {
  return (
    <section>
      <div className="section-head"><h2>{title ?? "Latest news"}</h2></div>
      <div className="card">
      {news.length === 0 ? (
        <p className="muted">No headlines right now. Please check back in a few minutes.</p>
      ) : (
        <ul className="news">
          {news.map((n) => (
            <li key={n.url}>
              <div>
                <a href={n.url} target="_blank" rel="noopener noreferrer">{n.title}</a>
                <span className="muted">{title && !n.symbol.startsWith("^") && <strong>{n.symbol} </strong>}{n.source}, {new Date(n.published).toLocaleDateString(undefined, { dateStyle: "medium" })}</span>
              </div>
              {/* A picture that will not load is hidden, leaving a plain headline. */}
              {n.image && <img src={n.image} alt="" width={96} height={72} loading="lazy" referrerPolicy="no-referrer" onError={(e) => { e.currentTarget.hidden = true; }} />}
            </li>
          ))}
        </ul>
      )}
      <p className="muted note">Daily closing prices and headlines from Yahoo Finance. They may be delayed, and nothing here is financial advice.</p>
      </div>
    </section>
  );
}

const HEIGHT = 220;
const PAD = { top: 12, right: 12, bottom: 28, left: 60 };

function Chart({ index, range }: { index: Index; range: Range }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, []);

  const points = inRange(index, range);
  const closes = points.map((p) => p.close);
  const low = Math.min(...closes);
  const high = Math.max(...closes);
  const spread = (high - low || high || 1) * 0.08;
  const min = low - spread;
  const max = high + spread;
  const x = (i: number) => PAD.left + (i / (points.length - 1)) * Math.max(0, width - PAD.left - PAD.right);
  const y = (v: number) => PAD.top + (1 - (v - min) / (max - min)) * (HEIGHT - PAD.top - PAD.bottom);

  const raw = (max - min) / 4;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * magnitude).find((s) => s >= raw)!;
  const ticks: number[] = [];
  for (let t = Math.ceil(min / step) * step; t <= max; t += step) ticks.push(t);

  const at = hover ?? points.length - 1;
  const change = percent(points[0].close, points[at].close);
  const today = dayChange(index, index.points.length - points.length + at);
  const clamp = (i: number) => Math.max(0, Math.min(points.length - 1, i));

  function onKeyDown(e: React.KeyboardEvent) {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!move) return;
    e.preventDefault();
    setHover(clamp(at + move));
  }

  return (
    <div className="chart" ref={box}>
      <p className="readout">
        <span className="muted">Close on {day(points[at].date, { dateStyle: "medium" })}</span>
        <strong>{level(points[at].close)}</strong>
        {today !== null && <span className={changeTone(index, today)}>{signed(today)}% on the day</span>}
        <span className="muted">{signed(change)}% since {day(points[0].date, { dateStyle: "medium" })}</span>
      </p>
      <svg
        width={width}
        height={HEIGHT}
        tabIndex={0}
        role="img"
        aria-label={`${index.name} daily closes from ${day(points[0].date, { dateStyle: "medium" })} to ${day(points[points.length - 1].date, { dateStyle: "medium" })}. Lowest ${level(low)}, highest ${level(high)}. Use the left and right arrow keys to read each day.`}
        onPointerMove={(e) => {
          const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
          setHover(clamp(Math.round(((px - PAD.left) / (width - PAD.left - PAD.right)) * (points.length - 1))));
        }}
        onPointerLeave={() => setHover(null)}
        onBlur={() => setHover(null)}
        onKeyDown={onKeyDown}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line className="grid" x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
            <text x={PAD.left - 10} y={y(t)} dy="0.32em" textAnchor="end">{fmt(t, { maximumFractionDigits: step < 1 ? 2 : 0 })}</text>
          </g>
        ))}
        {[0, Math.floor((points.length - 1) / 2), points.length - 1].map((i, n) => (
          <text key={i} x={x(i)} y={HEIGHT - 6} textAnchor={(["start", "middle", "end"] as const)[n]}>
            {day(points[i].date, range === "1Y" ? { month: "short", year: "numeric" } : { month: "short", day: "numeric" })}
          </text>
        ))}
        <polyline className={`line ${changeTone(index, dayChange(index) ?? 0)}`} points={points.map((p, i) => `${x(i)},${y(p.close)}`).join(" ")} />
        {hover !== null && <line className="cross" x1={x(at)} x2={x(at)} y1={PAD.top} y2={HEIGHT - PAD.bottom} />}
        <circle className={`dot ${changeTone(index, dayChange(index) ?? 0)}`} cx={x(at)} cy={y(points[at].close)} r={5} />
      </svg>
    </div>
  );
}
