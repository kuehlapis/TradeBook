import type { IChartApi } from "lightweight-charts";
import { useRef, useState } from "react";
import { api, useLoad, type Candle, type Earnings, type Index, type Market, type Report, type Watchlist } from "./api";
import { EarningsPanel } from "./Earnings";
import { signed } from "./format";
import { CandleChart } from "./CandleChart";
import { isIntraday, KINDS, RANGES, SIZE_NAMES, SIZES, STUDIES, STUDY_NAMES, type Kind, type Range, type Size, type Study } from "./chartOptions";
import { changeTone, dayChange, isVix, level, VixNote } from "./Market";
import { Discussion } from "./Discussion";
import { Holding } from "./Holding";
import { capture, SaveCapture } from "./Journal";
import { Menu, Option } from "./Menu";

const REFRESH_MS = 60_000;
const NO_REPORTS: Report[] = []; // one array, so the chart isn’t redrawn while they load

// One market, or one of your stocks, full size. Drag to move, scroll or pinch to zoom.
export default function MarketDetail({ symbol, stock = false, signedIn }: { symbol: string; stock?: boolean; signedIn: boolean }) {
  // range: null after picking a candle size by hand, which then shows the latest stretch of candles.
  const [{ size, range }, setView] = useState<{ size: Size; range: Range | null }>({ size: "1D", range: "6M" });
  const [kind, setKind] = useState<Kind>("Candles");
  const [studies, setStudies] = useState<Study[]>(["MA 20", "MA 50"]);
  const panel = useRef<HTMLElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const [captured, setCaptured] = useState<{ picture: Blob; id: number } | null>(null);

  const from = `/${stock ? "stocks" : "market"}/${encodeURIComponent(symbol)}`;
  // Only for the name and the day's change. The chart still works without them.
  const { data: index } = useLoad(stock ? null : symbol, async () => {
    const find = (among: { indices: Index[] }) => among.indices.find((i) => i.symbol === symbol);
    return find(await api<Market>("/market")) ?? find(await api<Watchlist>("/watchlist")) ?? null;
  });
  const { data: earnings } = useLoad(from, () => api<Earnings>(`${from}/earnings`)); // an extra: the chart works without it
  const { data: loaded, error, reload: load } = useLoad(`${from} ${size}`, async () => ({ size, candles: await api<Candle[]>(`${from}?size=${size}`) }), REFRESH_MS);

  const candles = loaded?.size === size ? loaded.candles : null;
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
      {stock && <Holding symbol={symbol} />}
      <section className="card terminal" ref={panel}>
        <div className="toolbar">
          <Menu name="Timeframe" label={size}>
            {Object.entries(SIZES).map(([group, sizes]) => (
              <div key={group}>
                <p>{group}</p>
                {Object.entries(sizes).map(([s, text]) => <Option key={s} on={s === size} onPick={() => setView({ size: s as Size, range: null })}>{text}</Option>)}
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
            <button key={r} className="range" aria-pressed={r === range} onClick={() => setView({ size: RANGES[r][0], range: r })}>{r}</button>
          ))}
        </div>
        <p className="muted note">
          Each {kind === "Candles" ? "candle" : kind === "Bars" ? "bar" : "point"} covers {SIZE_NAMES[size]}. Drag to move, scroll or pinch to zoom, double-click an axis to reset it.
          {isIntraday(size) ? " Times are local to the exchange." : earnings && earnings.past.length > 0 && " E marks an earnings report: green beat the forecast, red missed it."} Prices from Yahoo Finance may be delayed.
        </p>
        {index && isVix(index) && <VixNote />}
      </section>
      {earnings && <EarningsPanel data={earnings} />}
      <Discussion key={symbol} symbol={symbol} path={`${from}/discussion`} />
      {captured && <SaveCapture key={captured.id} symbol={symbol} picture={captured.picture} onClose={() => setCaptured(null)} />}
    </>
  );
}
