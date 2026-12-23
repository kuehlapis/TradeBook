// Candle sizes, grouped like TradingView's timeframe list.
export const SIZES = {
  Minutes: { "5m": "5 minutes", "15m": "15 minutes", "30m": "30 minutes" },
  Hours: { "1h": "1 hour" },
  Days: { "1D": "1 day", "1W": "1 week", "1M": "1 month" },
} as const;
export const SIZE_NAMES = { ...SIZES.Minutes, ...SIZES.Hours, ...SIZES.Days };
export type Size = keyof typeof SIZE_NAMES;
export const isIntraday = (s: Size) => s in SIZES.Minutes || s in SIZES.Hours;
// How much to show at once. Each comes with the candle size that suits it, and days back from the latest candle.
export const RANGES = {
  "1D": ["5m", 0], "5D": ["15m", 6], "1M": ["30m", 30], "6M": ["1D", 182], YTD: ["1D", "year"], "1Y": ["1D", 365], "5Y": ["1W", 1826], All: ["1M", "all"],
} as const satisfies Record<string, readonly [Size, number | "year" | "all"]>;
export type Range = keyof typeof RANGES;
export const KINDS = ["Candles", "Bars", "Line", "Area"] as const;
export type Kind = (typeof KINDS)[number];
export const hasOhlc = (k: Kind) => k === "Candles" || k === "Bars";
export const STUDIES = ["MA 20", "MA 50", "RSI"] as const;
export type Study = (typeof STUDIES)[number];
export const STUDY_NAMES: Record<Study, string> = { "MA 20": "Moving average, 20", "MA 50": "Moving average, 50", RSI: "Relative strength index (RSI)" };
export const STUDY_COLOURS = { "MA 20": "nervous", "MA 50": "accent", RSI: "normal" } as const;
