import { useCallback, useId, useState } from "react";
import { fmt, tone as toneOf } from "./format";

const HEIGHT = 220;
const PAD = { top: 12, right: 12, bottom: 28, left: 60 };
const YEAR_MS = 300 * 86_400_000; // from about here on, the dates below need their year

// One line over time. The words above it follow the mouse, finger or arrow keys. Needs at least two points.
// tone: one colour for the whole line, or "sign" for green above zero and red below it.
export function LineChart({ points, tone, label, readout }: { points: { date: string; value: number }[]; tone: string; label: string; readout: (at: number) => React.ReactNode }) {
  const colours = useId();
  const [width, setWidth] = useState(0);
  const [hover, setHover] = useState<number | null>(null);

  const box = useCallback((el: HTMLDivElement) => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const values = points.map((p) => p.value);
  const last = points.length - 1;
  const low = Math.min(...values);
  const high = Math.max(...values);
  const spread = (high - low || Math.abs(high) || 1) * 0.08;
  const min = low - spread;
  const max = high + spread;
  const x = (i: number) => PAD.left + (i / last) * Math.max(0, width - PAD.left - PAD.right);
  const y = (v: number) => PAD.top + (1 - (v - min) / (max - min)) * (HEIGHT - PAD.top - PAD.bottom);

  const raw = (max - min) / 4;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * magnitude).find((s) => s >= raw)!;
  const ticks: number[] = [];
  for (let t = Math.ceil(min / step); t * step <= max; t++) ticks.push(t * step + 0); // + 0: or zero could show as "−0"
  const big = Math.max(Math.abs(min), max) >= 1_000_000; // "1.25M": the full number has no room

  const clamp = (i: number) => Math.max(0, Math.min(last, i));
  const at = clamp(hover ?? last);
  const long = Date.parse(points[last].date) - Date.parse(points[0].date) > YEAR_MS;
  // A date alone is a calendar day, so read it as UTC or it can shift by one in some time zones. With a time it is a moment.
  const under = (i: number) => points[i].date.includes("T") ? new Date(points[i].date).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : new Date(points[i].date).toLocaleDateString(undefined, { timeZone: "UTC", month: "short", ...(long ? { year: "numeric" } : { day: "numeric" }) });

  function onKeyDown(e: React.KeyboardEvent) {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!move) return;
    e.preventDefault();
    setHover(clamp(at + move));
  }

  return (
    <div className="chart" ref={box}>
      <p className="readout">{readout(at)}</p>
      <svg
        width={width}
        height={HEIGHT}
        tabIndex={0}
        role="img"
        aria-label={`${label} Use the left and right arrow keys to read each day.`}
        onPointerMove={(e) => {
          const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
          setHover(clamp(Math.round(((px - PAD.left) / (width - PAD.left - PAD.right)) * last)));
        }}
        onPointerLeave={() => setHover(null)}
        onBlur={() => setHover(null)}
        onKeyDown={onKeyDown}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line className="grid" x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} />
            <text x={PAD.left - 10} y={y(t)} dy="0.32em" textAnchor="end">{fmt(t, big ? { notation: "compact", maximumFractionDigits: 2 } : { maximumFractionDigits: step < 1 ? 2 : 0 })}</text>
          </g>
        ))}
        {(last > 1 ? [0, Math.floor(last / 2), last] : [0, last]).map((i) => (
          <text key={i} x={x(i)} y={HEIGHT - 6} textAnchor={i === 0 ? "start" : i === last ? "end" : "middle"}>{under(i)}</text>
        ))}
        {tone === "sign" && (
          <linearGradient id={colours} gradientUnits="userSpaceOnUse" x1={0} x2={0} y1={0} y2={HEIGHT}>
            {/* Both stops at zero, so the colour changes at once. + 1: a line lying on zero is all green. */}
            <stop offset={(y(0) + 1) / HEIGHT} stopColor="var(--color-gain-line)" />
            <stop offset={(y(0) + 1) / HEIGHT} stopColor="var(--color-loss-line)" />
          </linearGradient>
        )}
        <polyline className={`line ${tone}`} style={tone === "sign" ? { stroke: `url(#${colours})` } : undefined} points={points.map((p, i) => `${x(i)},${y(p.value)}`).join(" ")} />
        {hover !== null && <line className="cross" x1={x(at)} x2={x(at)} y1={PAD.top} y2={HEIGHT - PAD.bottom} />}
        <circle className={`dot ${tone === "sign" ? toneOf(points[at].value) : tone}`} cx={x(at)} cy={y(points[at].value)} r={5} />
      </svg>
    </div>
  );
}
