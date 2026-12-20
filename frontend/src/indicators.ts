// Both give one value per close, or null while there are too few closes to work one out.

export function movingAverage(closes: number[], length: number): (number | null)[] {
  let sum = 0;
  return closes.map((close, i) => {
    sum += close - (i >= length ? closes[i - length] : 0);
    return i >= length - 1 ? sum / length : null;
  });
}

// Wilder's RSI, the version TradingView shows: 0 to 100, how much of recent movement was upwards.
export function rsi(closes: number[], length = 14): (number | null)[] {
  let up = 0;
  let down = 0;
  return closes.map((close, i) => {
    if (i === 0) return null;
    const move = close - closes[i - 1];
    const [gain, loss] = [Math.max(move, 0), Math.max(-move, 0)];
    if (i <= length) {
      up += gain / length;
      down += loss / length;
    } else {
      up = (up * (length - 1) + gain) / length;
      down = (down * (length - 1) + loss) / length;
    }
    if (i < length) return null;
    return up + down === 0 ? 50 : (100 * up) / (up + down);
  });
}
