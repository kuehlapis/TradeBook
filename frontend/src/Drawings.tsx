import type { IChartApi, ISeriesApi, ISeriesPrimitive, Logical, SeriesType, Time } from "lightweight-charts";
import { useCallback, useRef, useState, type MouseEvent, type PointerEvent as Press } from "react";
import type { Candle } from "./api";
import { level } from "./Market";

const TOOLS = {
  move: ["Move the chart", "M9 2v14M2 9h14M9 2L7 4M9 2l2 2M9 16l-2-2M9 16l2-2M2 9l2-2M2 9l2 2M16 9l-2-2M16 9l-2 2"],
  pen: ["Pen", "M3 15l1-4 8-8 3 3-8 8zM10.5 4.5l3 3"],
  line: ["Trend line", "M4 14L14 4M2.5 14a1.5 1.5 0 103 0 1.5 1.5 0 10-3 0M12.5 4a1.5 1.5 0 103 0 1.5 1.5 0 10-3 0"],
  text: ["Text", "M4 4h10M9 4v11M7 15h4"],
  level: ["Price level", "M2 9h14M9 7.5v3"],
  box: ["Box", "M3 5h12v8H3z"],
  eraser: ["Eraser", "M7 15l-4-4 7-7 5 5-6 6zM6.5 7.5l5 5M9 15h6"],
} as const;
type Tool = keyof typeof TOOLS;
const REACH = 14; // how near, in pixels, the eraser has to come

// Points are [time, price], not pixels, so a drawing stays on its candles at any zoom, candle size or screen.
type Spot = [time: number, price: number];
type Shape = { kind: "pen" | "line" | "level" | "box" | "text"; points: Spot[]; text?: string };
type XY = { x: number; y: number };

// shortcut: kept in this browser only; store them with the account if people want them on every device.
const load = (key: string): Shape[] => {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "[]");
  } catch {
    return []; // storage is blocked or damaged
  }
};
const save = (key: string, shapes: Shape[]) => {
  try {
    localStorage.setItem(key, JSON.stringify(shapes));
  } catch {
    // full or blocked: the drawing still shows until the page closes
  }
};

// Where a time sits among the candles, as a fraction: 2.5 is halfway between the third and the fourth.
function toIndex(times: number[], t: number): number {
  const last = times.length - 1;
  const step = (times[last] - times[0]) / last;
  if (t <= times[0]) return (t - times[0]) / step;
  if (t >= times[last]) return last + (t - times[last]) / step;
  let low = 0;
  let high = last;
  while (high - low > 1) {
    const mid = (low + high) >> 1;
    if (times[mid] <= t) low = mid;
    else high = mid;
  }
  return low + (t - times[low]) / (times[high] - times[low]);
}
function toTime(times: number[], i: number): number {
  const last = times.length - 1;
  const step = (times[last] - times[0]) / last;
  if (i <= 0) return times[0] + i * step;
  if (i >= last) return times[last] + (i - last) * step;
  const low = Math.floor(i);
  return times[low] + (i - low) * (times[low + 1] - times[low]);
}

function distance(p: XY, a: XY, b: XY): number {
  const [dx, dy] = [b.x - a.x, b.y - a.y];
  const along = dx || dy ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / (dx * dx + dy * dy))) : 0;
  return Math.hypot(p.x - a.x - along * dx, p.y - a.y - along * dy);
}

export function Drawings({ chart, series, candles, symbol, colour }: { chart: IChartApi; series: ISeriesApi<SeriesType>; candles: Candle[]; symbol: string; colour: string }) {
  const key = `drawings:${symbol}`;
  const [tool, setTool] = useState<Tool>("move");
  const [shapes, setShapes] = useState(() => load(key));
  const [past, setPast] = useState<Shape[][]>([]);
  const [typing, setTyping] = useState<{ spot: Spot; at: XY } | null>(null);
  const draft = useRef<Shape | null>(null);
  const finger = useRef<number | null>(null); // the one finger, pen or mouse button now drawing
  const penUsed = useRef(false); // once a pen is used, touches are a resting hand
  const redraw = useRef(() => {});
  const times = candles.map((c) => c.time);
  const now = useRef({ times, shapes });
  now.current = { times, shapes };

  // The chart's index-to-pixel scale is a straight line, so two points give all of it.
  const scale = () => {
    const start = chart.timeScale().logicalToCoordinate(0 as Logical) ?? 0;
    return { start, step: (chart.timeScale().logicalToCoordinate(1 as Logical) ?? 1) - start };
  };
  const toXY = ([t, price]: Spot): XY => {
    const { start, step } = scale();
    return { x: start + toIndex(now.current.times, t) * step, y: series.priceToCoordinate(price) ?? -1 };
  };
  const toSpot = ({ x, y }: XY): Spot => {
    const { start, step } = scale();
    return [toTime(now.current.times, (x - start) / step), series.coordinateToPrice(y) ?? 0];
  };
  const width = () => chart.timeScale().width();
  const outline = (s: Shape): XY[] => {
    const at = s.points.map(toXY);
    if (s.kind === "level") return [{ x: 0, y: at[0].y }, { x: width(), y: at[0].y }];
    if (s.kind === "box") return [at[0], { x: at[1].x, y: at[0].y }, at[1], { x: at[0].x, y: at[1].y }, at[0]];
    if (s.kind === "text") return [{ x: at[0].x, y: at[0].y - 5 }, { x: at[0].x + (s.text?.length ?? 0) * 8, y: at[0].y - 5 }]; // about 8px a letter
    return at.length > 1 ? at : [at[0], { x: at[0].x + 0.1, y: at[0].y }]; // a tap with the pen leaves a dot
  };

  // Drawn by the chart itself, so it moves and zooms with the candles.
  const attach = useCallback(() => {
    const layer: ISeriesPrimitive<Time> = {
      attached: ({ requestUpdate }) => { redraw.current = requestUpdate; },
      paneViews: () => [{
        zOrder: () => "top",
        renderer: () => ({
          draw: (target) => target.useMediaCoordinateSpace(({ context: c }) => {
            c.strokeStyle = c.fillStyle = colour;
            c.lineWidth = 2;
            c.lineCap = c.lineJoin = "round";
            const font = getComputedStyle(document.body).fontFamily;
            const paper = getComputedStyle(document.documentElement).getPropertyValue("--color-paper");
            for (const s of [...now.current.shapes, ...(draft.current ? [draft.current] : [])]) {
              const line = outline(s);
              if (s.kind === "text") {
                const [p] = s.points.map(toXY);
                c.font = `600 15px ${font}`;
                c.lineWidth = 4;
                c.strokeStyle = paper; // an edge around the letters keeps them readable over candles
                c.strokeText(s.text ?? "", p.x, p.y);
                c.fillText(s.text ?? "", p.x, p.y);
                c.lineWidth = 2;
                c.strokeStyle = colour;
                continue;
              }
              c.beginPath();
              line.forEach((p, i) => (i ? c.lineTo(p.x, p.y) : c.moveTo(p.x, p.y)));
              c.stroke();
              if (s.kind === "level") { c.font = `12px ${font}`; c.fillText(level(s.points[0][1]), 12, line[0].y - 6); }
              if (s.kind === "box") { c.globalAlpha = 0.12; c.fill(); c.globalAlpha = 1; }
            }
          }),
        }),
      }],
    };
    series.attachPrimitive(layer);
    // The chart is already removed by now and takes the layer with it. Detaching would make it redraw, which fails.
    return () => { layer.paneViews = () => []; redraw.current = () => {}; };
  }, [chart, series, colour]);

  function put(next: Shape[]) {
    setShapes(next);
    save(key, next);
    now.current = { times, shapes: next }; // at once: the chart may draw before React does
    redraw.current();
  }

  function change(next: Shape[]) {
    setPast((p) => [...p, shapes]);
    put(next);
  }
  function undo() {
    const before = past[past.length - 1];
    setPast(past.slice(0, -1));
    put(before);
  }

  const at = (e: { clientX: number; clientY: number }, box: DOMRect): XY => ({
    x: Math.max(0, Math.min(width(), e.clientX - box.left)),
    y: Math.max(0, Math.min(chart.panes()[0].getHeight(), e.clientY - box.top)), // stay on the prices, not on the RSI below
  });
  function erase(p: XY) {
    const hit = [...shapes].reverse().find((s) => outline(s).some((b, i, line) => i > 0 && distance(p, line[i - 1], b) < REACH));
    if (hit) change(shapes.filter((s) => s !== hit));
  }
  function down(e: Press<HTMLDivElement>) {
    if (e.pointerType === "pen") penUsed.current = true;
    if (tool === "text" || finger.current !== null || e.button !== 0 || (penUsed.current && e.pointerType === "touch")) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    finger.current = e.pointerId;
    const p = at(e, e.currentTarget.getBoundingClientRect());
    if (tool === "eraser") return erase(p);
    const spot = toSpot(p);
    draft.current = { kind: tool as Shape["kind"], points: tool === "line" || tool === "box" ? [spot, spot] : [spot] };
    redraw.current();
  }
  // On click, not on press: a press would take the typing box's focus away again.
  function write(e: MouseEvent<HTMLDivElement>) {
    if (tool !== "text" || e.target !== e.currentTarget) return;
    const p = at(e, e.currentTarget.getBoundingClientRect());
    setTyping({ spot: toSpot(p), at: { x: Math.min(p.x, Math.max(0, width() - 220)), y: p.y } });
  }
  function finishText(text: string) {
    if (typing && text.trim()) change([...shapes, { kind: "text", points: [typing.spot], text: text.trim() }]);
    setTyping(null);
  }
  function move(e: Press<HTMLDivElement>) {
    if (e.pointerId !== finger.current) return;
    const box = e.currentTarget.getBoundingClientRect();
    if (tool === "eraser") return erase(at(e, box));
    const d = draft.current;
    if (!d) return;
    if (d.kind === "pen") {
      // A pen reports more points than the screen redraws: use them all for a smooth line.
      const all = e.nativeEvent.getCoalescedEvents?.() ?? [];
      for (const one of all.length ? all : [e.nativeEvent]) d.points.push(toSpot(at(one, box)));
    } else d.points[d.points.length - 1] = toSpot(at(e, box));
    redraw.current();
  }
  function up(e: Press<HTMLDivElement>, keep: boolean) {
    if (e.pointerId !== finger.current) return;
    finger.current = null;
    const d = draft.current;
    draft.current = null;
    if (!d) return;
    const [a, b] = [toXY(d.points[0]), toXY(d.points[d.points.length - 1])];
    const tooSmall = (d.kind === "line" || d.kind === "box") && Math.hypot(a.x - b.x, a.y - b.y) < 6;
    if (keep && !tooSmall) change([...shapes, d]);
    else redraw.current();
  }

  return (
    <>
      <div className="tools" ref={attach} role="toolbar" aria-label="Drawing tools">
        {(Object.keys(TOOLS) as Tool[]).map((t) => (
          <button key={t} type="button" title={TOOLS[t][0]} aria-label={TOOLS[t][0]} aria-pressed={t === tool} onClick={() => setTool(t)}>
            <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><path d={TOOLS[t][1]} /></svg>
          </button>
        ))}
        <button type="button" title="Undo" aria-label="Undo" disabled={!past.length} onClick={undo}>
          <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><path d="M6 3L3 6l3 3M3 6h7a4 4 0 010 8H6" /></svg>
        </button>
        <button type="button" title="Clear all drawings" aria-label="Clear all drawings" disabled={!shapes.length} onClick={() => change([])}>
          <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true"><path d="M3 5h12M7 5V3h4v2M5 5l1 10h6l1-10" /></svg>
        </button>
      </div>
      {tool !== "move" && (
        <div className={`sheet ${tool}`} onPointerDown={down} onPointerMove={move} onPointerUp={(e) => up(e, true)} onPointerCancel={(e) => up(e, false)} onClick={write}>
          {typing && (
            <input key={typing.spot.join()} autoFocus maxLength={80} aria-label="Text on the chart" placeholder="Type, then press Enter" style={{ left: typing.at.x, top: typing.at.y }}
              onBlur={(e) => finishText(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") setTyping(null); }} />
          )}
        </div>
      )}
    </>
  );
}
