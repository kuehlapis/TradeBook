import { api, useLoad, type Performance, type Position, type Rate } from "./api";
import { PerformanceChart } from "./PerformanceChart";
import { ProfitCalendar } from "./ProfitCalendar";

const REFRESH_MS = 5 * 60_000; // past days don't change, and the latest one follows the totals above

// The chart and the calendar, from one request. Give it a new key for another broker.
export function OverTime(props: { broker: string | null; trades: number; positions: Position[]; ccy: string; rate: Rate | null }) {
  const { broker, trades } = props;
  const past = useLoad(
    `performance ${trades}`, // a new trade changes the past too
    () => api<Performance>(`/performance${broker === null ? "" : `?account=${encodeURIComponent(broker)}`}`),
    REFRESH_MS,
  );
  return (
    <>
      <PerformanceChart past={past} {...props} />
      <ProfitCalendar past={past} {...props} />
    </>
  );
}
