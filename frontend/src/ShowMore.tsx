export const FEW = 20; // rows a long list starts with

// Under a long list: how much of it is showing, and buttons to show more or fewer rows. `limit` is how many may show.
export function ShowMore({ what, total, limit, onLimit }: { what: string; total: number; limit: number; onLimit: (limit: number) => void }) {
  if (total <= FEW) return null;
  const left = total - limit;
  return (
    <div className="ranges show-more">
      <span className="muted" role="status">Showing {Math.min(limit, total)} of {total} {what}</span>
      {left > 0 && <button type="button" className="range" onClick={() => onLimit(limit + FEW)}>Show {Math.min(FEW, left)} more</button>}
      {left > FEW && <button type="button" className="range" onClick={() => onLimit(total)}>Show all</button>}
      {limit > FEW && <button type="button" className="range" onClick={() => onLimit(FEW)}>Show fewer</button>}
    </div>
  );
}
