import type { IChartApi } from "lightweight-charts";
import { useMemo, useState } from "react";
import type { Candle, Report } from "./api";
import { CandleCanvas, token, type Ready } from "./CandleCanvas";
import { STUDIES, STUDY_COLOURS, type Kind, type Range, type Study } from "./chartOptions";
import { Drawings } from "./Drawings";
import { verdict } from "./Earnings";
import { fmt, signed } from "./format";
import { movingAverage, rsi } from "./indicators";
import { level } from "./Market";

// The chart with its drawings, and the figures for the candle under the pointer.
export function CandleChart({ shared, symbol, name, candles, kind, studies, intraday, range, reports }: { shared: { current: IChartApi | null }; symbol: string; name: string; candles: Candle[]; kind: Kind; studies: Study[]; intraday: boolean; range: Range | null; reports: Report[] }) {
  const [ready, setReady] = useState<Ready | null>(null);
  const [hover, setHover] = useState<number | null>(null);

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

  const values = useMemo(() => {
    const closes = candles.map((c) => c.close);
    return { "MA 20": movingAverage(closes, 20), "MA 50": movingAverage(closes, 50), RSI: rsi(closes) };
  }, [candles]);

  const onReady = (now: Ready | null) => { shared.current = now?.chart ?? null; setReady(now); };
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
      <CandleCanvas label={`${name} price chart. The latest close is ${level(candles[candles.length - 1].close)}.`} candles={candles} kind={kind} intraday={intraday} range={range} studies={studies} values={values} reported={reported} onReady={onReady} onHover={setHover} />
    </div>
  );
}
