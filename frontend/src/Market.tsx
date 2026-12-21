import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Logo } from "./Logo";
import { api, useEvery, useLive, withLive, type Index, type Market as MarketData, type NewsFeed, type Story, type Watchlist } from "./api";
// Photo: "Pink mountain sunset" by Simon Berger, CC0 (no credit required).
// https://commons.wikimedia.org/wiki/File:Altmünster_-_Pink_mountain_sunset.jpg
import dusk from "./assets/dusk.jpg";
import { EarningsSoon } from "./Earnings";
import { fmt, signed, tone } from "./format";
import { Menu } from "./Menu";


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
  useEvery(useCallback(() => api<MarketData>("/market").then(setData).catch(() => {}), []), PRICES_MS); // keeps what it has if one try fails
  const live = useLive(data?.indices.map((i) => i.symbol) ?? []);

  return (
    <main>
      <section className="hero">
        <img className="photo" src={dusk} alt="" />
        <div className="scrim" />
        <div className="wrap">
          <div className="intro">{intro}</div>
          <div className="card">
            {error ? <Failed error={error} retry={load} /> : data ? <Indices indices={data.indices.map((i) => withLive(i, live))} /> : loading}
          </div>
        </div>
      </section>
      <div className="wrap below">
        {data && <News news={data.news} />}
      </div>
    </main>
  );
}

const PRICES_MS = 60_000;
const NEWS_MS = 5 * 60_000;

export const NEWS = "#/news"; // a tab of the markets page

export function Markets({ news }: { news: boolean }) {
  return (
    <>
      <h1>Markets</h1>
      <nav className="tabs" aria-label="Markets">
        <a href="#/" aria-current={news ? undefined : "page"}>Watchlist</a>
        <a href={NEWS} aria-current={news ? "page" : undefined}>News</a>
      </nav>
      {news ? <NewsTab /> : <WatchlistTab />}
    </>
  );
}

// The page people land on after signing in: the stocks they hold or starred. Until there are any, the largest US ones to pick from.
function WatchlistTab() {
  const [data, setData] = useState<MarketData | null>(null);
  const [feed, setFeed] = useState<Watchlist | null>(null);
  const [error, setError] = useState("");
  const [starError, setStarError] = useState("");

  const load = useCallback(() => {
    setError("");
    Promise.all([api<MarketData>("/market"), api<Watchlist>("/watchlist")])
      .then(([market, own]) => { setFeed(own); setData(market); })
      .catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  useEvery(useCallback(() => Promise.all([api<MarketData>("/market"), api<Watchlist>("/watchlist")]).then(([market, own]) => { setFeed(own); setData(market); }).catch(() => {}), []), PRICES_MS);
  const live = useLive([...(data?.indices ?? []), ...(feed?.indices ?? [])].map((i) => i.symbol));

  if (error) return <Failed error={error} retry={load} />;
  if (!data || !feed) return loading;
  const { symbols: own, held } = feed;

  async function toggleStar(symbol: string) {
    setStarError("");
    try {
      await api(`/watchlist/${encodeURIComponent(symbol)}`, { method: own.includes(symbol) ? "DELETE" : "PUT" });
      load();
    } catch (e) {
      setStarError((e as Error).message);
    }
  }

  const vix = data.indices.find(isVix);
  const rows = (own.length > 0 ? feed.indices : data.indices.filter((i) => !isVix(i))).map((i) => withLive(i, live));
  const missing = own.filter((s) => !feed.indices.some((i) => i.symbol === s));
  return (
    <>
      {starError && <p className="error" role="alert">Couldn’t update your watchlist: {starError}</p>}
      {vix && <section><MoodFlag vix={vix} /></section>}
      {own.length > 0 && <EarningsSoon watched={own.join()} />}
      <section>
        <div className="filter">
          <h2>{own.length > 0 ? "Watchlist" : "Start your watchlist"}</h2>
          <FindMarket added={own} onAdd={toggleStar} />
          <Menu name="About this list">
            <p>Stocks you hold are added for you. Search to add others, and press a star to remove one.</p>
            <p>Small charts show the last month. Colours and changes are for the latest trading day.</p>
          </Menu>
        </div>
        {own.length === 0 && <p className="muted">These are the largest US companies and the Nasdaq. Star the ones you want to follow, or search for others.</p>}
        {rows.length === 0 ? noPrices : <div className="card">
          <ul className="indices">
            {rows.map((i) => (
              <li key={i.symbol}>
                <a className="row" href={held.includes(i.symbol) ? `#/stock/${encodeURIComponent(i.symbol)}` : link(i.symbol)}><RowCells index={i} /></a>
                <button className="star" aria-pressed={own.includes(i.symbol)} aria-label={`Star ${i.name}`} onClick={() => toggleStar(i.symbol)}>
                  <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3l-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z" /></svg>
                </button>
              </li>
            ))}
          </ul>
        </div>}
        {missing.length > 0 && <p className="muted">No price right now for {missing.join(", ")}.</p>}
      </section>
    </>
  );
}

const STORIES = 18; // shown at first, and added by each "Show more"

function NewsTab() {
  const [feed, setFeed] = useState<NewsFeed | null>(null);
  const [filtering, setFiltering] = useState(false);
  const [general, setGeneral] = useState(false);
  const [hidden, setHidden] = useState<string[]>([]); // on the watchlist, but unticked here
  const [shown, setShown] = useState(STORIES);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [changeError, setChangeError] = useState("");
  const filterButton = useRef<HTMLButtonElement>(null);
  const filterBox = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const away = (e: PointerEvent) => { if (!filterBox.current?.contains(e.target as Node)) setFiltering(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, []);

  const load = useCallback(() => {
    setError("");
    return api<NewsFeed>("/news").then(setFeed).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(() => { load(); }, [load]);
  useEvery(useCallback(() => api<NewsFeed>("/news").then(setFeed).catch(() => {}), []), NEWS_MS);

  async function change(method: "PUT" | "DELETE", symbol: string) {
    setChangeError("");
    setStatus(method === "PUT" ? `Adding ${symbol}…` : `Removing ${symbol}…`);
    try {
      await api(`/watchlist/${encodeURIComponent(symbol)}`, { method });
      setHidden((now) => now.filter((s) => s !== symbol));
      await load();
      setStatus(method === "PUT" ? `Added ${symbol} to your watchlist.` : `Removed ${symbol} from your watchlist.`);
    } catch (e) {
      setStatus("");
      setChangeError((e as Error).message);
    }
  }
  function add(symbol: string) {
    setFiltering(false); // done: back to the news
    filterButton.current?.focus();
    change("PUT", symbol);
  }

  if (error) return <Failed error={error} retry={load} />;
  if (!feed) return loading;
  const own = feed.tracked.map((t) => t.symbol);
  const everything = general || own.length === 0;
  const ticked = feed.tracked.filter((t) => !hidden.includes(t.symbol));
  const stories = feed.news.filter((n) => n.symbols.some((s) => !hidden.includes(s) && (everything || own.includes(s))));
  const names = ticked.map((t) => (t.symbol.startsWith("^") ? t.name : t.symbol));
  const title = everything ? (hidden.length === 0 ? "All news" : "General market news") : hidden.length === 0 ? "News about your watchlist" : names.length === 0 ? "No stocks ticked" : names.length <= 4 ? `News about ${names.join(", ")}` : `News about ${names.length} stocks`;
  return (
    <>
      {own.length === 0 && <p className="muted">Your watchlist is empty, so this is general market news. Press Filter to add stocks to follow.</p>}
      <News news={stories.slice(0, shown)} title={title} tags={own} empty={ticked.length === 0 && !everything ? "Tick at least one stock in the filter to see its news." : undefined} action={<>
        <div className="menu" ref={filterBox} onKeyDown={(e) => { if (e.key === "Escape" && !e.defaultPrevented) { setFiltering(false); filterButton.current?.focus(); } }} onBlur={(e) => { if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) setFiltering(false); }}>
          <button type="button" className="secondary" ref={filterButton} aria-expanded={filtering} aria-controls="news-filter" onClick={() => setFiltering(!filtering)}>Filter</button>
          {filtering && (
            <div className="filter-panel" id="news-filter">
              <FindMarket added={own} onAdd={add} />
              <ul className="indices">
                {feed.tracked.map((t) => (
                  <li key={t.symbol}>
                    <label className="pick"><input type="checkbox" checked={!hidden.includes(t.symbol)} onChange={(e) => { setShown(STORIES); setHidden(e.target.checked ? hidden.filter((s) => s !== t.symbol) : [...hidden, t.symbol]); }} />{t.name}{t.name !== t.symbol && !t.symbol.startsWith("^") && <span className="muted">{t.symbol}</span>}</label>
                    <button type="button" className="link" aria-label={`Remove ${t.name}`} onClick={() => change("DELETE", t.symbol)}>Remove</button>
                  </li>
                ))}
                <li><label className="pick"><input type="checkbox" checked={everything} disabled={own.length === 0} onChange={(e) => { setShown(STORIES); setGeneral(e.target.checked); }} />General market news</label></li>
              </ul>
            </div>
          )}
        </div>
        <p className="muted" role="status">{status}</p>
      </>}>
        {changeError && <p className="error" role="alert">Couldn’t change your watchlist: {changeError}</p>}
      </News>
      {stories.length > shown && <button className="secondary" onClick={() => setShown(shown + STORIES)}>Show more</button>}
    </>
  );
}

const sparkNote = <p className="muted">Small charts show the last month. Colours and changes are for the latest trading day.</p>;

function RowCells({ index }: { index: Index }) {
  const change = dayChange(index);
  return (
    <>
      <span className="named"><Logo symbol={index.symbol} name={index.name} /><span>{index.name}{!index.symbol.startsWith("^") && <span className="muted"> {index.symbol}</span>}</span></span>
      <Sparkline index={index} />
      <span>{level(index.points[index.points.length - 1].close)}</span>
      <span className={changeTone(index, change ?? 0)}>{signed(change)}%</span>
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

type Match = { symbol: string; name: string };

// Shows matches while you type. Picking one, pressing Escape or clicking elsewhere closes them.
// With `field` it is the symbol box of a form: the text belongs to the form, and picking a match fills it in.
export function FindMarket({ added = [], onAdd, field }: { added?: string[]; onAdd: (symbol: string) => void; field?: { value: string; onChange: (text: string) => void } }) {
  const id = useId();
  const [typed, setTyped] = useState("");
  const [text, setText] = field ? [field.value, field.onChange] : [typed, setTyped];
  const settled = useRef(field?.value); // what was just picked, or there from the start, needs no search
  const [found, setFound] = useState<Match[] | null>(null); // null = closed
  const [active, setActive] = useState(0);
  const [status, setStatus] = useState("");
  const query = text.trim();

  useEffect(() => {
    setFound(null);
    setStatus("");
    if (query.length < 2 || query === settled.current) return;
    let current = true; // false once more is typed, so a slow early answer can't replace a later one
    const wait = setTimeout(() => {
      setStatus("Searching…");
      api<Match[]>(`/search?q=${encodeURIComponent(query)}`)
        .then((rows) => {
          if (!current) return;
          setFound(rows);
          const exact = rows.findIndex((r) => r.symbol === query.toUpperCase());
          setActive(Math.max(0, exact >= 0 ? exact : rows.findIndex((r) => !added.includes(r.symbol))));
          setStatus(rows.length ? "" : "Nothing found. Try a shorter name or the Yahoo symbol, such as TSLA or ^STI.");
        })
        .catch((e: Error) => { if (current) setStatus(e.message); });
    }, 250);
    return () => { current = false; clearTimeout(wait); };
  }, [query]); // not `added`: a change there must not reopen the list

  function pick(match: Match | undefined) {
    if (!match || added.includes(match.symbol)) return;
    if (field) settled.current = match.symbol;
    else setText("");
    setFound(null);
    onAdd(match.symbol);
  }
  function onKeyDown(e: React.KeyboardEvent) {
    if (!found?.length) return;
    const move = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (move) setActive((active + move + found.length) % found.length);
    else if (e.key === "Enter") pick(found[active]);
    else if (e.key === "Escape") setFound(null);
    else return;
    e.preventDefault();
  }
  const open = Boolean(found?.length);
  const combobox = { role: "combobox", "aria-expanded": open, "aria-controls": id, "aria-autocomplete": "list", "aria-activedescendant": open ? `${id}-${active}` : undefined, autoComplete: "off", maxLength: 40, value: text, onChange: (e: React.ChangeEvent<HTMLInputElement>) => setText(e.target.value), onKeyDown } as const;
  return (
    <div className="find" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) { setFound(null); setStatus(""); } }}>
      {field
        ? <label>Symbol<input {...combobox} required autoFocus pattern="[A-Za-z0-9.\-\^=]{1,20}" title="Pick a match, or type the Yahoo symbol, such as AAPL or D05.SI" placeholder="Apple or AAPL" /></label>
        : <input {...combobox} type="search" aria-label="Add a stock or market" placeholder="Search to add a stock or market" />}
      <p className="options" role="status">{status}</p>
      {found && found.length > 0 && (
        <ul className="options" id={id} role="listbox" aria-label="Matches">
          {found.map((f, i) => (
            // mousedown would take the focus from the box and close the list before the click lands
            <li key={f.symbol} id={`${id}-${i}`} role="option" aria-selected={i === active} aria-disabled={added.includes(f.symbol)} onMouseDown={(e) => e.preventDefault()} onPointerEnter={() => setActive(i)} onClick={() => pick(f)}>
              <span className="named"><Logo symbol={f.symbol} name={f.name} /><span>{f.name}</span></span><span className="muted">{added.includes(f.symbol) ? "Added" : f.symbol}</span>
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

// tags: symbols to name beside the stories about them.
function News({ news, title = "Latest news", tags = [], empty = "No headlines right now. Please check back in a few minutes.", action, children }: { news: Story[]; title?: string; tags?: string[]; empty?: string; action?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <section>
      <div className={action ? "filter" : "section-head"}><h2>{title}</h2>{action}</div>
      {children}
      <div className="card">
      {news.length === 0 ? (
        <p className="muted">{empty}</p>
      ) : (
        <ul className="news">
          {news.map((n) => (
            <li key={n.url}>
              <div>
                <a href={n.url} target="_blank" rel="noopener noreferrer">{n.title}</a>
                <span className="muted">{n.symbols.filter((s) => tags.includes(s) && !s.startsWith("^")).map((s) => <strong key={s}>{s} </strong>)}{n.source}, {new Date(n.published).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</span>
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
