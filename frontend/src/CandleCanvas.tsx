import { AreaSeries, BarSeries, CandlestickSeries, createChart, createSeriesMarkers, HistogramSeries, LineSeries, type IChartApi, type ISeriesApi, type ISeriesMarkersPluginApi, type Time, type UTCTimestamp } from "lightweight-charts";
import { Component, createRef } from "react";
import type { Candle, Report } from "./api";
import { hasOhlc, RANGES, STUDIES, STUDY_COLOURS, type Kind, type Range, type Study } from "./chartOptions";
import { beat } from "./Earnings";

type Price = ISeriesApi<"Candlestick" | "Bar" | "Line" | "Area">;
export type Ready = { chart: IChartApi; price: Price };
type Props = {
  label: string; candles: Candle[]; kind: Kind; intraday: boolean; range: Range | null; studies: Study[];
  values: Record<Study, (number | null)[]>; reported: Map<number, Report>;
  onReady: (ready: Ready | null) => void; onHover: (time: number | null) => void;
};

// The chart library cannot read oklch() tokens, so let the browser turn them into rgba().
export function token(name: string, alpha = 1) {
  const c = document.createElement("canvas").getContext("2d")!;
  c.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(`--color-${name}`);
  c.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = c.getImageData(0, 0, 1, 1).data;
  return `rgba(${r}, ${g}, ${b}, ${(a / 255) * alpha})`;
}

// The chart library draws by itself, outside React. This class passes it what changed. `kind` and `intraday` are fixed: give it a new key to change them.
export class CandleCanvas extends Component<Props> {
  private box = createRef<HTMLDivElement>();
  private now: { api: IChartApi; price: Price; volume: ISeriesApi<"Histogram">; lines: Map<Study, ISeriesApi<"Line">>; marks: ISeriesMarkersPluginApi<Time>; shown?: Range | null } | null = null;

  componentDidMount() {
    const { kind, intraday } = this.props;
    const c = createChart(this.box.current!, {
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
    c.subscribeCrosshairMove((e) => this.props.onHover(e.point && e.time ? (e.time as number) : null));
    this.now = { api: c, price, volume, lines: new Map(), marks: createSeriesMarkers(price as ISeriesApi<"Line">) };
    this.drawPrices();
    this.drawReports();
    this.drawStudies();
    this.props.onReady({ chart: c, price });
  }
  componentDidUpdate(old: Props) {
    const { candles, range, reported, values, studies } = this.props;
    if (candles !== old.candles || range !== old.range) this.drawPrices();
    if (reported !== old.reported) this.drawReports();
    if (values !== old.values || studies !== old.studies) this.drawStudies();
  }
  componentWillUnmount() {
    this.props.onReady(null);
    this.now?.api.remove();
    this.now = null;
  }

  private drawPrices() {
    const { candles, kind, range } = this.props;
    const now = this.now!;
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
  }
  private drawReports() {
    const colours = [token("loss-line"), token("muted"), token("gain-line")];
    this.now!.marks.setMarkers([...this.props.reported].sort(([a], [b]) => a - b).map(([time, r]) => ({ time: time as UTCTimestamp, position: "belowBar", shape: "circle", text: "E", color: colours[Math.sign(beat(r)) + 1] })));
  }
  private drawStudies() {
    const { candles, values, studies } = this.props;
    const { api: c, lines } = this.now!;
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
  }

  render() {
    return <div className="candles" ref={this.box} role="img" aria-label={this.props.label} />;
  }
}
