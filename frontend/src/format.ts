export const fmt = (v: number, digits: Intl.NumberFormatOptions) => v.toLocaleString(undefined, digits).replace("-", "−");
// Gains and losses always carry a sign, so nobody has to rely on the colour.
export const signed = (v: string | number | null) =>
  v === null ? "—" : fmt(Number(v), { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "exceptZero" });
export const tone = (v: string | number | null) => (v === null || Number(v) === 0 ? "" : Number(v) > 0 ? "gain" : "loss");
export const money = (v: string | number | null, ccy = "") =>
  v === null ? "—" : `${ccy} ${fmt(Number(v), { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`.trim();
export const num = (v: string) => fmt(Number(v), { maximumFractionDigits: 4 });

// What a date-and-time box expects: local time, to the minute.
export const toLocal = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
