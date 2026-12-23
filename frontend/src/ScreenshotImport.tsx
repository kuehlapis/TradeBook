import { Suspense, use, useState } from "react";
import { api, type Portfolio } from "./api";
import { Dialog } from "./Dialog";
import { prepare, readUpload } from "./readScreenshot";
import { CURRENCIES, toPosition, toRow } from "./screenshotRows";
import { ScreenshotReview, type Reading, type Saved } from "./ScreenshotReview";

// Can the site read screenshots? Asked when the user opens the upload.
export const canRead = () => api<{ shared: boolean }>("/screenshots").then((r) => r.shared, () => false);

const supported = (t: { currency: string | null }) => !t.currency || CURRENCIES.includes(t.currency);

type Batch = { readings: Reading[]; skipped: number; problems: string[]; errors: string[] };

// Reads every file at once. One that fails doesn’t lose the others.
async function readFiles(files: File[], brokers: string[]): Promise<Batch> {
  const results = await Promise.allSettled(files.map(async (file) => {
    const upload = await prepare(file);
    return { upload, found: await readUpload(upload) };
  }));
  const batch: Batch = { readings: [], skipped: 0, problems: [], errors: [] };
  results.forEach((result, i) => {
    const { name } = files[i];
    const about = (text: string) => (files.length > 1 ? `${name}: ${text}` : text);
    if (result.status === "rejected") {
      batch.errors.push(about((result.reason as Error).message));
      return;
    }
    const { upload, found } = result.value;
    const trades = found.trades.filter(supported);
    const positions = found.positions.filter(supported);
    batch.skipped += found.trades.length + found.positions.length - trades.length - positions.length;
    batch.problems.push(...found.problems.map(about));
    // Each broker is reviewed on its own, as its lines are saved under one name.
    const broker = brokers.find((b) => b.toLowerCase() === found.broker?.toLowerCase()) ?? found.broker?.slice(0, 40) ?? "";
    let reading = batch.readings.find((r) => r.broker.toLowerCase() === broker.toLowerCase());
    if (!reading) batch.readings.push((reading = { rows: [], broker, files: [] }));
    const start = reading.rows.length;
    reading.rows.push(...trades.map((t, n) => toRow(t, start + n)), ...positions.map((p, n) => toPosition(p, start + trades.length + n)));
    reading.files.push({ name, url: URL.createObjectURL(upload), pdf: upload.type === "application/pdf" });
  });
  return batch;
}

async function loadSaved(): Promise<Saved> {
  const { trades: logged, positions } = await api<Portfolio>("/portfolio");
  return { logged, held: positions.filter((p) => Number(p.quantity) !== 0) };
}

function Picker({ ready, busy, onPick }: { ready: Promise<boolean>; busy: boolean; onPick: (files: File[]) => void }) {
  if (!use(ready)) return <p>Reading screenshots and PDFs is off. You can log trades by hand.</p>;
  return (
    <>
      <label>Screenshots or PDFs of your filled orders or your holdings
        <input type="file" multiple accept="image/*,application/pdf" disabled={busy} onChange={(e) => { const files = [...(e.target.files ?? [])]; e.target.value = ""; if (files.length) onPick(files); }} />
      </label>
      <p className="muted">Your files are sent to Google’s Gemini AI to be read. TradeBook deletes them once they’ve been read, but Google may keep them. Crop your name and account number out of a screenshot first. A PDF is sent whole, with any personal details in it.</p>
      <p className="muted">You can choose several at once. Each one counts towards a daily limit. PDFs can be up to 3.5 MB.</p>
    </>
  );
}

export function ScreenshotImport({ ready, brokers, onSaved, onClose }: { ready: Promise<boolean>; brokers: string[]; onSaved: () => void; onClose: () => void }) {
  const [read, setRead] = useState<Batch | null>(null);
  const [known, setKnown] = useState<Saved>({ held: [], logged: [] });
  const [finished, setFinished] = useState<Reading[]>([]); // the brokers whose lines were saved
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const pending = read?.readings.some((r) => r.rows.length > 0 && !finished.includes(r));

  async function pick(files: File[]) {
    setBusy(`Reading your ${files.length === 1 ? "file" : `${files.length} files`}. This can take a minute or two.`);
    setError("");
    setSaved("");
    setFinished([]);
    read?.readings.forEach((r) => r.files.forEach((f) => URL.revokeObjectURL(f.url)));
    setRead(null);
    try {
      // Fetched now, so trades saved a moment ago count as already logged, and alongside, so they add no wait.
      const [batch, now] = await Promise.all([readFiles(files, brokers), loadSaved()]);
      setKnown(now);
      setRead(batch);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function finish(reading: Reading, done: number, failed: string) {
    setError(failed);
    if (done) {
      setSaved(`Saved ${done} ${done === 1 ? "line" : "lines"}.`);
      if (!failed) setFinished((now) => [...now, reading]);
      onSaved();
    }
    // So what was just saved, even if its answer got lost, counts as logged in every list still open.
    await loadSaved().then(setKnown).catch(() => {});
    setBusy("");
  }

  return (
    <Dialog title="Add from screenshots or PDFs" warning={busy || pending ? "Close this? Anything you haven’t saved will be lost." : undefined} onClose={onClose}>
      <div className="shot">
        <Suspense fallback={<p className="muted" role="status">Loading…</p>}><Picker ready={ready} busy={Boolean(busy)} onPick={pick} /></Suspense>
        <p role="status">{busy || saved}</p>
        {error && <p className="error" role="alert">{error}</p>}
        {read && read.errors.length > 0 && <div className="error" role="alert">{read.errors.map((e, i) => <p key={i}>{e}</p>)}</div>}
        {read && read.skipped > 0 && <p>{read.skipped} {read.skipped === 1 ? "line was" : "lines were"} left out: TradeBook only supports USD and SGD.</p>}
        {read && read.problems.length > 0 && pending && (
          <div className="doubt">
            <strong>Gemini couldn’t read everything.</strong> Fill in the empty boxes yourself, or upload a clearer file.
            <ul>{read.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
          </div>
        )}
        {read && read.readings.length > 0 && read.readings.every((r) => r.rows.length === 0) && <p>No completed trades or holdings found.</p>}
        {read?.readings.map((r) => <ScreenshotReview key={r.files[0].url} read={r} saved={known} brokers={brokers} busy={Boolean(busy)} onSaving={() => { setBusy("Saving…"); setError(""); }} onSaved={(done, failed) => finish(r, done, failed)} />)}
      </div>
    </Dialog>
  );
}
