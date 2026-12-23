import { Suspense, use, useState } from "react";
import { api, type Position, type TradeRow } from "./api";
import { Dialog } from "./Dialog";
import { readPicture, toJpeg } from "./readScreenshot";
import { CURRENCIES, toPosition, toRow } from "./screenshotRows";
import { ScreenshotReview, type Reading } from "./ScreenshotReview";

// Can the site read screenshots? Asked when the user opens the upload.
export const canRead = () => api<{ shared: boolean }>("/screenshots").then((r) => r.shared, () => false);

async function readFile(file: File, brokers: string[]): Promise<Reading> {
  const jpeg = await toJpeg(file);
  // Fetched now, so trades saved a moment ago count as already logged, and alongside, so they add no wait.
  const [{ broker: seen, trades: found, positions, problems }, logged, now] = await Promise.all([readPicture(jpeg), api<TradeRow[]>("/trades"), api<Position[]>("/positions")]);
  const supported = (t: { currency: string | null }) => !t.currency || CURRENCIES.includes(t.currency);
  const usable = found.filter(supported);
  const holdings = positions.filter(supported);
  return {
    rows: [...usable.map(toRow), ...holdings.map((p, i) => toPosition(p, usable.length + i))],
    broker: brokers.find((b) => b.toLowerCase() === seen?.toLowerCase()) ?? seen?.slice(0, 40) ?? "",
    held: now.filter((p) => Number(p.quantity) !== 0),
    logged,
    preview: URL.createObjectURL(jpeg),
    skipped: found.length + positions.length - usable.length - holdings.length,
    problems,
  };
}

function Picker({ ready, busy, onPick }: { ready: Promise<boolean>; busy: boolean; onPick: (file: File) => void }) {
  if (!use(ready)) return <p>Reading screenshots is off. You can log trades by hand.</p>;
  return (
    <>
      <label>Screenshot of your filled orders or your holdings
        <input type="file" accept="image/*" disabled={busy} onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) onPick(file); }} />
      </label>
      <p className="muted">The picture is sent to Google’s Gemini AI to be read. TradeBook deletes it once it’s been read, but Google may keep it. Crop out your name and account number first.</p>
      <p className="muted">There’s a daily limit on screenshots.</p>
    </>
  );
}

export function ScreenshotImport({ ready, brokers, onSaved, onClose }: { ready: Promise<boolean>; brokers: string[]; onSaved: () => void; onClose: () => void }) {
  const [read, setRead] = useState<Reading | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  async function pick(file: File) {
    setBusy("Reading your screenshot. This can take a minute or two.");
    setError("");
    setSaved("");
    if (read) URL.revokeObjectURL(read.preview);
    setRead(null);
    try {
      setRead(await readFile(file, brokers));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  function finish(done: number, failed: string) {
    setBusy("");
    setError(failed);
    if (!done) return;
    setSaved(`Saved ${done} ${done === 1 ? "line" : "lines"}.`);
    onSaved();
  }

  return (
    <Dialog title="Add from a screenshot" warning={busy || (read?.rows.length && !saved) ? "Close this? Anything you haven’t saved will be lost." : undefined} onClose={onClose}>
      <div className="shot">
        <Suspense fallback={<p className="muted" role="status">Loading…</p>}><Picker ready={ready} busy={Boolean(busy)} onPick={pick} /></Suspense>
        <p role="status">{busy || saved}</p>
        {error && <p className="error" role="alert">{error}</p>}
        {read && read.skipped > 0 && <p>{read.skipped} {read.skipped === 1 ? "line was" : "lines were"} left out: TradeBook only supports USD and SGD.</p>}
        {read && read.problems.length > 0 && !saved && (
          <div className="doubt">
            <strong>Gemini couldn’t read everything.</strong> Fill in the empty boxes yourself, or upload a clearer screenshot.
            <ul>{read.problems.map((p) => <li key={p}>{p}</li>)}</ul>
          </div>
        )}
        {read && read.rows.length === 0 && <p>No completed trades or holdings found in that screenshot.</p>}
        {read && <ScreenshotReview read={read} brokers={brokers} onSaving={() => { setBusy("Saving…"); setError(""); }} onSaved={finish} />}
      </div>
    </Dialog>
  );
}
