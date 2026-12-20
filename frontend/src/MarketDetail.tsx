import { AreaSeries, BarSeries, CandlestickSeries, createChart, createSeriesMarkers, HistogramSeries, LineSeries, type IChartApi, type ISeriesApi, type ISeriesMarkersPluginApi, type Time, type UTCTimestamp } from "lightweight-charts";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Candle, type Earnings, type Index, type Market, type Report, type Watchlist } from "./api";
import { beat, EarningsPanel, verdict } from "./Earnings";
import { fmt, signed } from "./format";
import { movingAverage, rsi } from "./indicators";
import { changeTone, dayChange, isVix, level, VixNote } from "./Market";
import { Discussion } from "./Discussion";
import { Drawings } from "./Drawings";
import { capture, SaveCapture } from "./Journal";
import { Menu, Option } from "./Menu";

// Candle sizes, grouped like TradingView's timeframe list.
const SIZES = {
  Minutes: { "5m": "5 minutes", "15m": "15 minutes", "30m": "30 minutes" },
  Hours: { "1h": "1 hour" },
  Days: { "1D": "1 day", "1W": "1 week", "1M": "1 month" },
} as const;
const SIZE_NAMES = { ...SIZES.Minutes, ...SIZES.Hours, ...SIZES.Days };
type Size = keyof typeof SIZE_NAMES;
const isIntraday = (s: Size) => s in SIZES.Minutes || s in SIZES.Hours;
// How much to show at once. Each comes with the candle size that suits it, and days back from the latest candle.
const RANGES = {
  "1D": ["5m", 0], "5D": ["15m", 6], "1M": ["30m", 30], "6M": ["1D", 182], YTD: ["1D", "year"], "1Y": ["1D", 365], "5Y": ["1W", 1826], All: ["1M", "all"],
} as const satisfies Record<string, readonly [Size, number | "year" | "all"]>;
type Range = keyof typeof RANGES;
const KINDS = ["Candles", "Bars", "Line", "Area"] as const;
type Kind = (typeof KINDS)[number];
const hasOhlc = (k: Kind) => k === "Candles" || k === "Bars";
const STUDIES = ["MA 20", "MA 50", "RSI"] as const;
type Study = (typeof STUDIES)[number];
const STUDY_NAMES: Record<Study, string> = { "MA 20": "Moving average, 20", "MA 50": "Moving average, 50", RSI: "Relative strength index (RSI)" };
const REFRESH_MS = 60_000;
const NO_REPORTS: Report[] = []; // one array, so the chart isn’t redrawn while they load

// One market, or one of your stocks, full size. Drag to move, scroll or pinch to zoom.
export default function MarketDetail({ symbol, stock = false, signedIn }: { symbol: string; stock?: boolean; signedIn: boolean }) {
  const [index, setIndex] = useState<Index | null>(null);
  // range: null after picking a candle size by hand, which then shows the latest stretch of candles.
  const [{ size, range }, setView] = useState<{ size: Size; range: Range | null }>({ size: "1D", range: "6M" });
  const [kind, setKind] = useState<Kind>("Candles");
  const [loaded, setLoaded] = useState<{ size: Size; candles: Candle[] } | null>(null);
  const [studies, setStudies] = useState<Study[]>(["MA 20", "MA 50"]);
  const [error, setError] = useState("");
  const panel = useRef<HTMLElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const [captured, setCaptured] = useState<{ picture: Blob; id: number } | null>(null);

  useEffect(() => {
    if (stock) return;
    // Only for the name and the day's change. The chart still works without them.
    const find = (from: { indices: Index[] }) => from.indices.find((i) => i.symbol === symbol);
    api<Market>("/market").then(async (m) => setIndex(find(m) ?? find(await api<Watchlist>("/watchlist")) ?? null)).catch(() => {});
  }, [symbol, stock]);

  const [earnings, setEarnings] = useState<Earnings | null>(null);
  useEffect(() => {
    // An extra: the chart works without it.
    api<Earnings>(`/${stock ? "stocks" : "market"}/${encodeURIComponent(symbol)}/earnings`).then(setEarnings).catch(() => {});
  }, [symbol, stock]);

  const latest = useRef(size);
  const load = useCallback(() => {
    latest.current = size;
    api<Candle[]>(`/${stock ? "stocks" : "market"}/${encodeURIComponent(symbol)}?size=${size}`)
      .then((candles) => {
        if (latest.current !== size) return; // a slower answer for a candle size no longer shown
        setLoaded({ size, candles });
        setError("");
      })
      .catch((e: Error) => latest.current === size && setError(e.message));
  }, [symbol, stock, size]);
  useEffect(() => {
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => clearInterval(id);
  }, [load]);

  const candles = loaded?.size === size ? loaded.candles : null;
  const show = (view: { size: Size; range: Range | null }) => { setError(""); setView(view); };
  const change = index && dayChange(index);
  const name = index?.name ?? symbol;

  async function toJournal() {
    if (!chart.current) return;
    try {
      const today = new Date().toLocaleDateString(undefined, { dateStyle: "medium" });
      const picture = await capture(chart.current, name === symbol ? symbol : `${name} (${symbol})`, `${[SIZE_NAMES[size], ...studies].join(", ")}. Saved ${today}`);
      setCaptured({ picture, id: Date.now() }); // the id gives every capture its own empty form
      if (document.fullscreenElement) document.exitFullscreen(); // the form is below the chart
    } catch (e) {
      window.alert((e as Error).message);
    }
  }
  return (
    <>
      <p className="back"><a href={stock ? "#/portfolio" : "#/"}>{stock ? "Back to portfolio" : "Back to markets"}</a></p>
      <h1>{name}</h1>
      {index && (
        <p className="readout">
          <span className="muted">Latest daily close</span>
          <strong>{level(index.points[index.points.length - 1].close)}</strong>
          {change !== null && <span className={changeTone(index, change)}>{signed(change)}% on the day</span>}
        </p>
      )}
      <section className="card terminal" ref={panel}>
        <div className="toolbar">
          <Menu name="Timeframe" label={size}>
            {Object.entries(SIZES).map(([group, sizes]) => (
              <div key={group}>
                <p>{group}</p>
                {Object.entries(sizes).map(([s, text]) => <Option key={s} on={s === size} onPick={() => show({ size: s as Size, range: null })}>{text}</Option>)}
              </div>
            ))}
          </Menu>
          <Menu name="Chart type" label={kind}>
            {KINDS.map((k) => <Option key={k} on={k === kind} onPick={() => setKind(k)}>{k}</Option>)}
          </Menu>
          <Menu name="Indicators" label={studies.length ? `Indicators (${studies.length})` : "Indicators"} keepOpen>
            {STUDIES.map((s) => (
              <Option key={s} on={studies.includes(s)} onPick={() => setStudies((on) => (on.includes(s) ? on.filter((x) => x !== s) : [...on, s]))}>{STUDY_NAMES[s]}</Option>
            ))}
          </Menu>
          <div className="last">
            {signedIn && candles && candles.length > 0 && <button className="range" onClick={toJournal}>Save to journal</button>}
            {document.fullscreenEnabled && (
              <button className="range" onClick={() => (document.fullscreenElement ? document.exitFullscreen() : panel.current?.requestFullscreen())}>Full screen</button>
            )}
          </div>
        </div>
        {candles && candles.length > 0 ? (
          <CandleChart key={`${symbol}${size}${kind}`} shared={chart} symbol={symbol} name={name} candles={candles} kind={kind} studies={studies} intraday={isIntraday(size)} range={range} reports={earnings?.past ?? NO_REPORTS} />
        ) : error || candles ? (
          <div className="state" role="alert">
            <p className="error">{error ? `Couldn’t load this chart: ${error}` : "No prices for this timeframe right now."}</p>
            <button className="secondary" onClick={load}>Try again</button>
          </div>
        ) : (
          <div className="skeleton" role="status" aria-label="Loading the chart"><span /><span /><span /></div>
        )}
        <div className="ranges" role="group" aria-label="How much to show">
          {(Object.keys(RANGES) as Range[]).map((r) => (
            <button key={r} className="range" aria-pressed={r === range} onClick={() => show({ size: RANGES[r][0], range: r })}>{r}</button>
          ))}
        </div>
        <p className="muted note">
          Each {kind === "Candles" ? "candle" : kind === "Bars" ? "bar" : "point"} covers {SIZE_NAMES[size]}. Drag to move, scroll or pinch to zoom, double-click an axis to reset it.
          {isIntraday(size) ? " Times are local to the exchange." : earnings && earnings.past.length > 0 && " E marks an earnings report: green beat the forecast, red missed it."} Prices from Yahoo Finance may be delayed.
        </p>
        {index && isVix(index) && <VixNote />}
      </section>
      {earnings && <EarningsPanel data={earnings} />}
      <Discussion key={symbol} symbol={symbol} path={`/${stock ? "stocks" : "market"}/${encodeURIComponent(symbol)}/discussion`} />
      {captured && <SaveCapture key={captured.id} symbol={symbol} picture={captured.picture} onClose={() => setCaptured(null)} />}
    </>
  );
}

const STUDY_COLOURS = { "MA 20": "nervous", "MA 50": "accent", RSI: "normal" } as const;

// The chart library cannot read oklch() tokens, so let the browser turn them into rgba().
function token(name: string, alpha = 1) {
  const c = document.createElement("canvas").getContext("2d")!;
  c.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(`--color-${name}`);
  c.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = c.getImageData(0, 0, 1, 1).data;
  return `rgba(${r}, ${g}, ${b}, ${(a / 255) * alpha})`;
}

function CandleChart({ shared, symbol, name, candles, kind, studies, intraday, range, reports }: { shared: { current: IChartApi | null }; symbol: string; name: string; candles: Candle[]; kind: Kind; studies: Study[]; intraday: boolean; range: Range | null; reports: Report[] }) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<{ api: IChartApi; price: ISeriesApi<"Candlestick" | "Bar" | "Line" | "Area">; volume: ISeriesApi<"Histogram">; lines: Map<Study, ISeriesApi<"Line">>; marks: ISeriesMarkersPluginApi<Time>; shown?: Range | null } | null>(null);
  const [ready, setReady] = useState<{ chart: IChartApi; price: ISeriesApi<"Candlestick" | "Bar" | "Line" | "Area"> } | null>(null);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const c = createChart(box.current!, {
      autoSize: true,
      layout: { background: { color: "transparent" }, panes: { separatorColor: token("rule") }, textColor: token("muted"), fontFamily: getComputedStyle(document.body).fontFamily },
      grid: { vertLines: { color: token("rule", 0.5) }, horzLines: { color: token("rule", 0.5) } },
      rightPriceScale: { borderColor: token("rule") },
      timeScale: { borderColor: token("rule"), timeVisible: intraday, secondsVisible: false },
      crosshair: { mode: 0 },
      handleScroll: { vertTouchDrag: false }, // a finger moving up or down still scrolls the page
    });
    const up = token("gain-line");
    const down = token("loss-line");
    const accent = token("accent");
    const price =
      kind === "Candles"
        ? c.addSeries(CandlestickSeries, { upColor: up, downColor: down, wickUpColor: up, wickDownColor: down, borderVisible: false })
        : kind === "Bars"
        ? c.addSeries(BarSeries, { upColor: up, downColor: down, thinBars: false })
        : kind === "Line"
        ? c.addSeries(LineSeries, { color: accent, lineWidth: 2 })
        : c.addSeries(AreaSeries, { lineColor: accent, lineWidth: 2, topColor: token("accent", 0.3), bottomColor: token("accent", 0) });
    price.priceScale().applyOptions({ scaleMargins: { top: 0.14, bottom: 0.24 } });
    const volume = c.addSeries(HistogramSeries, { priceScaleId: "", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
    c.subscribeCrosshairMove((e) => setHover(e.point && e.time ? (e.time as number) : null));
    chart.current = { api: c, price, volume, lines: new Map(), marks: createSeriesMarkers(price as ISeriesApi<"Line">) };
    shared.current = c;
    setReady({ chart: c, price });
    return () => { chart.current = shared.current = null; setReady(null); c.remove(); };
  }, [kind, intraday]);

  useEffect(() => {
    const now = chart.current!;
    const time = (c: Candle) => c.time as UTCTimestamp;
    if (hasOhlc(kind)) (now.price as ISeriesApi<"Candlestick">).setData(candles.map((c) => ({ ...c, time: time(c) })));
    else (now.price as ISeriesApi<"Area">).setData(candles.map((c) => ({ time: time(c), value: c.close })));
    const [up, down] = [token("gain-line", 0.4), token("loss-line", 0.4)]; // once, not per candle: each call makes a canvas
    const hasVolume = candles.some((c) => c.volume > 0); // some exchanges publish none
    now.volume.setData(hasVolume ? candles.map((c) => ({ time: time(c), value: c.volume, color: c.close >= c.open ? up : down })) : []);
    if (now.shown === range) return; // a refresh keeps the zoom
    now.shown = range;
    const view = now.api.timeScale();
    const last = candles[candles.length - 1].time;
    const back = range && RANGES[range][1];
    if (back === "all") view.fitContent();
    else if (back === null) view.setVisibleLogicalRange({ from: candles.length - 150, to: candles.length + 4 });
    else {
      const from = back === "year" ? Date.UTC(new Date(last * 1000).getUTCFullYear(), 0, 1) / 1000 : (Math.floor(last / 86400) - back) * 86400;
      view.setVisibleLogicalRange({ from: candles.findIndex((x) => x.time >= from) - 0.5, to: candles.length - 0.5 });
    }
  }, [candles, kind, range]);

  // Each report, by the time of the candle that covers its date.
  const reported = useMemo(() => {
    const found = new Map<number, Report>();
    if (intraday || candles.length === 0) return found;
    for (const r of reports) {
      const end = Date.parse(`${r.at.slice(0, 10)}T23:59:59Z`) / 1000;
      const candle = candles.filter((c) => c.time <= end).pop();
      if (candle) found.set(candle.time, r);
    }
    return found;
  }, [candles, reports, intraday]);
  useEffect(() => {
    const colours = [token("loss-line"), token("muted"), token("gain-line")];
    chart.current!.marks.setMarkers([...reported].sort(([a], [b]) => a - b).map(([time, r]) => ({ time: time as UTCTimestamp, position: "belowBar", shape: "circle", text: "E", color: colours[Math.sign(beat(r)) + 1] })));
  }, [reported, kind]);

  const values = useMemo(() => {
    const closes = candles.map((c) => c.close);
    return { "MA 20": movingAverage(closes, 20), "MA 50": movingAverage(closes, 50), RSI: rsi(closes) };
  }, [candles]);

  useEffect(() => {
    const { api: c, lines } = chart.current!;
    for (const study of STUDIES) {
      let line = lines.get(study);
      if (!studies.includes(study)) {
        if (line) c.removeSeries(line); // the RSI pane closes with its line
        lines.delete(study);
        continue;
      }
      if (!line) {
        line = c.addSeries(LineSeries, { color: token(STUDY_COLOURS[study]), lineWidth: 2, priceLineVisible: false, lastValueVisible: study === "RSI", crosshairMarkerVisible: false }, study === "RSI" ? 1 : 0);
        if (study === "RSI") {
          // The usual guide lines: above 70 is often called overbought, below 30 oversold.
          for (const price of [30, 70]) line.createPriceLine({ price, color: token("muted", 0.6), lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
          c.panes()[0].setStretchFactor(3);
          c.panes()[1].setStretchFactor(1);
        }
        lines.set(study, line);
      }
      line.setData(candles.flatMap((x, i) => (values[study][i] === null ? [] : [{ time: x.time as UTCTimestamp, value: values[study][i]! }])));
    }
  }, [candles, values, studies, kind, intraday]);

  const at = Math.max(0, hover === null ? candles.length - 1 : candles.findIndex((c) => c.time === hover));
  const c = candles[at];
  const move = at > 0 ? (c.close / candles[at - 1].close - 1) * 100 : null;
  const when = new Date(c.time * 1000).toLocaleString(undefined, { timeZone: "UTC", dateStyle: "medium", ...(intraday && { timeStyle: "short" }) });
  return (
    <div className="plot">
      {ready && candles.length > 1 && <Drawings chart={ready.chart} series={ready.price} candles={candles} symbol={symbol} colour={token("ink")} />}
      <dl className="ohlc">
        <div><dt>Date</dt><dd>{when}</dd></div>
        {(["open", "high", "low", "close"] as const).map((k) => <div key={k}><dt>{k[0].toUpperCase() + k.slice(1)}</dt><dd>{level(c[k])}</dd></div>)}
        <div><dt>Change</dt><dd>{move === null ? "—" : `${signed(move)}%`}</dd></div>
        {c.volume > 0 && <div><dt>Volume</dt><dd>{fmt(c.volume, { notation: "compact", maximumFractionDigits: 2 })}</dd></div>}
        {reported.has(c.time) && <div><dt>Earnings</dt><dd>{verdict(reported.get(c.time)!)}</dd></div>}
        {STUDIES.filter((s) => studies.includes(s)).map((s) => (
          <div key={s}><dt><i className={`key ${STUDY_COLOURS[s]}`} />{s}</dt><dd>{values[s][at] === null ? "—" : level(values[s][at]!)}</dd></div>
        ))}
      </dl>
      <div className="candles" ref={box} role="img" aria-label={`${name} price chart. The latest close is ${level(candles[candles.length - 1].close)}.`} />
    </div>
  );
}
