import { Suspense, use, useCallback, useRef, useState } from "react";
import { api, useLoad, type Portfolio, type ReadScreenshot } from "./api";
import { Dialog } from "./Dialog";
import { likelyBroker } from "./duplicates";
import { prepare, readUpload, waitForRead } from "./readScreenshot";
import { CURRENCIES, toPosition, toRow } from "./screenshotRows";
import { ScreenshotReview, type Reading, type Saved } from "./ScreenshotReview";
import { Toast } from "./Toast";
import { UploadStatus } from "./UploadStatus";

// Can the site read screenshots? Asked when the user opens the upload.
export const canRead = () => api<{ shared: boolean }>("/screenshots").then((r) => r.shared, () => false);

const supported = (t: { currency: string | null }) => !t.currency || CURRENCIES.includes(t.currency);

type Batch = { readings: Reading[]; skipped: number; problems: string[]; errors: string[] };

// Adds what was read from one file. Each broker is reviewed on its own, as its lines are saved under one name.
function add(batch: Batch, found: ReadScreenshot, brokers: string[], about = (text: string) => text): Reading {
  const trades = found.trades.filter(supported);
  const positions = found.positions.filter(supported);
  batch.skipped += found.trades.length + found.positions.length - trades.length - positions.length;
  batch.problems.push(...found.problems.map(about));
  const broker = brokers.find((b) => b.toLowerCase() === found.broker?.toLowerCase()) ?? found.broker?.slice(0, 40) ?? "";
  let reading = batch.readings.find((r) => r.broker.toLowerCase() === broker.toLowerCase());
  if (!reading) batch.readings.push((reading = { rows: [], broker, files: [] }));
  const start = reading.rows.length;
  reading.rows.push(...trades.map((t, n) => toRow(t, start + n)), ...positions.map((p, n) => toPosition(p, start + trades.length + n)));
  return reading;
}

const empty = (): Batch => ({ readings: [], skipped: 0, problems: [], errors: [] });

// The ones used last come first.
const brokersOf = (saved: Saved) => [...new Set(saved.logged.map((t) => t.account))];

// Reads every file at once. One that fails doesn’t lose the others.
async function readFiles(files: File[]): Promise<{ batch: Batch; now: Saved }> {
  const reads = Promise.allSettled(files.map(async (file) => {
    const upload = await prepare(file);
    return { upload, found: await readUpload(upload) };
  }));
  // Fetched now, so trades saved a moment ago count as already logged, and alongside, so they add no wait.
  const [results, now] = await Promise.all([reads, loadSaved()]);
  const batch = empty();
  results.forEach((result, i) => {
    const { name } = files[i];
    const about = (text: string) => (files.length > 1 ? `${name}: ${text}` : text);
    if (result.status === "rejected") {
      batch.errors.push(about((result.reason as Error).message));
      return;
    }
    const { upload, found } = result.value;
    add(batch, found, brokersOf(now), about).files.push({ name, url: URL.createObjectURL(upload), pdf: upload.type === "application/pdf" });
  });
  nameBrokers(batch, now.logged);
  return { batch, now };
}

async function loadSaved(): Promise<Saved> {
  const { trades: logged, positions } = await api<Portfolio>("/portfolio");
  return { logged, held: positions.filter((p) => Number(p.quantity) !== 0) };
}

function nameBrokers(batch: Batch, logged: Saved["logged"]) {
  for (const r of batch.readings) r.broker ||= likelyBroker(r.rows.filter((x) => x.kind === "trade"), logged);
}

// A file sent to the Telegram bot. Azure has already deleted it, so there is nothing to show beside the lines.
async function loadSent(id: string): Promise<{ batch: Batch; now: Saved }> {
  const [found, now] = await Promise.all([waitForRead(id), loadSaved()]);
  const batch = empty();
  add(batch, found, brokersOf(now));
  nameBrokers(batch, now.logged);
  return { batch, now };
}

function Picker({ ready, busy, onPick }: { ready: Promise<boolean>; busy: boolean; onPick: (files: File[]) => void }) {
  if (!use(ready)) return <p>Reading screenshots and PDFs is off. You can log trades by hand.</p>;
  return (
    <>
      <label>Screenshots or PDFs of your filled orders or your holdings
        <input type="file" multiple accept="image/*,application/pdf" disabled={busy} onChange={(e) => { const files = [...(e.target.files ?? [])]; e.target.value = ""; if (files.length) onPick(files); }} />
      </label>
      <p className="muted">Your files are sent to Google’s Gemini AI to be read. TradeBook deletes them once they’ve been read, but Google may keep them. Crop your name and account number out of a screenshot first. A PDF is sent whole, with any personal details in it.</p>
      <p className="muted">You can choose several at once. Each one counts towards a daily limit. PDFs can be up to 3.5 MB. They’re read in the background, so you can keep using TradeBook.</p>
    </>
  );
}

const outcome = ({ readings }: Batch) => (readings.length === 0 ? "Your files couldn’t be read" : readings.some((r) => r.rows.length > 0) ? "Trades processed" : "No trades found");

// sentId: check a file sent to the Telegram bot, instead of choosing one here.
// open: false while it is collapsed. The files are still being read, so the rest of the site can be used.
export function ScreenshotImport({ ready, sentId, open, onOpen, onSaved, onClose }: { ready: Promise<boolean> | null; sentId: string | null; open: boolean; onOpen: (open: boolean) => void; onSaved: () => void; onClose: () => void }) {
  const [toast, setToast] = useState("");
  const hideToast = useCallback(() => setToast(""), []);
  const showing = useRef(open); // what it is once the files are read, not when that began
  showing.current = open;
  function arrive(text: string) {
    if (showing.current) return;
    setToast(text);
    if (!document.querySelector("dialog[open]")) onOpen(true); // else they are in the middle of a form: it waits at the bottom right
  }
  const sent = useLoad(sentId, () => loadSent(sentId!).then((r) => { arrive(outcome(r.batch)); return r; }, (e) => { arrive("Your file couldn’t be read"); throw e; }));
  const [picked, setRead] = useState<Batch | null>(null);
  const read = picked ?? sent.data?.batch ?? null;
  const [loaded, setKnown] = useState<Saved | null>(null);
  const known = loaded ?? sent.data?.now ?? { held: [], logged: [] };
  const [finished, setFinished] = useState<Reading[]>([]); // the brokers whose lines were saved
  const [working, setBusy] = useState("");
  const [picking, setPicking] = useState(false);
  const reading = picking || Boolean(sentId && !sent.data && !sent.error);
  const busy = working || (reading ? "Reading your files. This can take a minute or two. You can collapse this and keep using TradeBook." : "");
  const [failed, setError] = useState("");
  const error = failed || sent.error;
  const [saved, setSaved] = useState("");
  const pending = read?.readings.some((r) => r.rows.length > 0 && !finished.includes(r));

  async function pick(files: File[]) {
    setPicking(true);
    onOpen(false); // reading takes a minute or two: it carries on at the bottom right, and opens again when done
    setError("");
    setSaved("");
    setFinished([]);
    read?.readings.forEach((r) => r.files.forEach((f) => URL.revokeObjectURL(f.url)));
    setRead(null);
    try {
      const { batch, now } = await readFiles(files);
      setKnown(now);
      setRead(batch);
      arrive(outcome(batch));
    } catch (e) {
      setError((e as Error).message);
      arrive("Your files couldn’t be read");
    } finally {
      setPicking(false);
    }
  }

  // left: how many good lines are still unsaved, as when saving a month at a time.
  async function finish(reading: Reading, done: number, failed: string, left: number) {
    setError(failed);
    if (done) {
      setSaved(`Saved ${done} ${done === 1 ? "line" : "lines"}.`);
      if (!failed && left === 0) setFinished((now) => [...now, reading]);
      onSaved();
    }
    // So what was just saved, even if its answer got lost, counts as logged in every list still open.
    await loadSaved().then(setKnown).catch(() => {});
    setBusy("");
  }

  return (
    <>
    {!open && <UploadStatus reading={reading} onOpen={() => onOpen(true)} />}
    {open && <Dialog title={sentId ? "Add from Telegram" : "Add from screenshots or PDFs"} warning={working || pending ? "Close this? Anything you haven’t saved will be lost." : undefined} closeLabel={reading ? "Collapse" : undefined} onClose={reading ? () => onOpen(false) : onClose}>
      <div className="shot">
        {sentId ? <p className="muted">Your file is in your Telegram chat. Open it there to check these lines.</p>
          : ready && <details className="picker" open={!pending}>{/* out of the way while there are lines to check */}
            <summary>Choose other files</summary>
            <Suspense fallback={<p className="muted" role="status">Loading…</p>}><Picker ready={ready} busy={Boolean(busy)} onPick={pick} /></Suspense>
          </details>}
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
        {read?.readings.map((r, i) => <ScreenshotReview key={i} read={r} saved={known} brokers={brokersOf(known)} busy={Boolean(busy)} onSaving={() => { setBusy("Saving…"); setError(""); }} onSaved={(done, failed, left) => finish(r, done, failed, left)} />)}
      </div>
    </Dialog>}
    {toast && <Toast text={toast} onGone={hideToast} />}
    </>
  );
}
