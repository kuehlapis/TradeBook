import { useEffect, useState } from "react";
import { api, ApiError, type Position, type ReadPosition, type ReadScreenshot, type ReadTrade, type TradeRow } from "./api";
import { BrokerInput } from "./Broker";
import { findDuplicates } from "./duplicates";
import { money, num } from "./format";

type Row = { id: number; kind: "trade" | "position"; include: boolean; timed: boolean; again: boolean; symbol: string; side: string; quantity: string; price: string; fee: string; currency: string; when: string; total: string; shown: string };

const CURRENCIES = ["USD", "SGD"];
const MAX_EDGE = 2400;

// Shrinks and re-saves the picture as a JPEG. That also drops hidden details, such as where a photo was taken.
async function toJpeg(file: File): Promise<Blob> {
  const image = await createImageBitmap(file).catch(() => { throw new Error("That file isn’t an image this browser can open."); });
  const scale = Math.min(1, MAX_EDGE / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(image.width * scale);
  canvas.height = Math.round(image.height * scale);
  canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("That image couldn’t be prepared."))), "image/jpeg", 0.9));
}

const POLL_MS = 2000;
const GIVE_UP_MS = 120_000;
type Read = { status: "pending" } | { status: "failed"; error: string } | ({ status: "done" } & ReadScreenshot);

// Azure reads the picture in the background. Where that isn’t set up, the server reads it while we wait.
async function readPicture(jpeg: Blob): Promise<ReadScreenshot> {
  const link = await api<{ id: string; url: string }>("/screenshots/uploads", { method: "POST" }).catch((e) => {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  });
  if (!link) {
    const body = new FormData();
    body.append("file", jpeg, "screenshot.jpg");
    return api<ReadScreenshot>("/screenshots", { method: "POST", body });
  }
  const sent = await fetch(link.url, { method: "PUT", body: jpeg, headers: { "x-ms-blob-type": "BlockBlob" } }).catch(() => null);
  if (!sent?.ok) throw new Error("Your screenshot couldn’t be uploaded. Please try again.");
  for (const end = Date.now() + GIVE_UP_MS; Date.now() < end; ) {
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    const read = await api<Read>(`/screenshots/${link.id}`).catch((e): Read => {
      if (e instanceof ApiError && e.status < 500) throw e;
      return { status: "pending" }; // a hiccup: the picture is still being read, so ask again
    });
    if (read.status === "done") return read;
    if (read.status === "failed") throw new Error(read.error);
  }
  throw new Error("Reading your screenshot is taking too long. Please try again later.");
}

const toLocal = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);

// The same check as in screenshots.py, kept up to date while the user corrects a line.
function wrongSum({ quantity, price, total }: Row) {
  if (!quantity || !price || !total) return null;
  const sum = Number(quantity) * Number(price);
  const rounding = (Number(quantity) * 10 ** -(price.split(".")[1]?.length ?? 0)) / 2;
  return Math.abs(sum - Number(total)) > rounding + Number(total) / 100 ? sum : null;
}

function toRow(t: ReadTrade, id: number): Row {
  const when = t.at ? toLocal(new Date(t.at)) : t.date ? `${t.date}T${t.time ?? "12:00"}` : "";
  const shown = t.at && t.time && when !== `${t.date}T${t.time}` ? `${t.date} ${t.time}, ${t.zone!.split("/").pop()!.replaceAll("_", " ")} time` : "";
  return { id, kind: "trade", include: false, timed: Boolean(t.date && t.time), again: false, symbol: t.symbol ?? "", side: t.side ?? "", quantity: t.quantity ?? "", price: t.price ?? "", fee: t.fee ?? "0", currency: t.currency && CURRENCIES.includes(t.currency) ? t.currency : "", when, total: t.amount ?? "", shown };
}

// A holding is saved as one purchase at its average cost, so it has no fee or time of its own.
const toPosition = (p: ReadPosition, id: number): Row => ({ id, kind: "position", include: false, timed: false, again: false, symbol: p.symbol ?? "", side: "BUY", quantity: p.quantity ?? "", price: p.average_cost ?? "", fee: "0", currency: p.currency && CURRENCIES.includes(p.currency) ? p.currency : "", when: "", total: p.total_cost ?? "", shown: "" });

export function ScreenshotImport({ brokers, onSaved, onClose }: { brokers: string[]; onSaved: () => void; onClose: () => void }) {
  const [shared, setShared] = useState<boolean>(); // can the site read screenshots? undefined = still asking
  useEffect(() => { api<{ shared: boolean }>("/screenshots").then((r) => setShared(r.shared)).catch(() => setShared(false)); }, []);
  const [rows, setRows] = useState<Row[] | null>(null);
  const [held, setHeld] = useState<Position[]>([]);
  const [logged, setLogged] = useState<TradeRow[]>([]);
  const [since, setSince] = useState("");
  const [broker, setBroker] = useState("");
  const [skipped, setSkipped] = useState(0);
  const [problems, setProblems] = useState<string[]>([]);
  const [preview, setPreview] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  async function read(file: File | undefined) {
    if (!file) return;
    setBusy("Reading your screenshot. This can take a minute or two.");
    setError("");
    setSaved("");
    setRows(null);
    setProblems([]);
    try {
      const jpeg = await toJpeg(file);
      setPreview((old) => { if (old) URL.revokeObjectURL(old); return URL.createObjectURL(jpeg); });
      const { broker: seen, trades: found, positions, problems: hard } = await readPicture(jpeg);
      const [trades, now] = await Promise.all([api<TradeRow[]>("/trades"), api<Position[]>("/positions")]); // fetched now, so trades saved a moment ago count as already logged
      const supported = (t: { currency: string | null }) => !t.currency || CURRENCIES.includes(t.currency);
      const usable = found.filter(supported);
      const holdings = positions.filter(supported);
      setProblems(hard);
      setLogged(trades);
      setHeld(now.filter((p) => Number(p.quantity) !== 0));
      setBroker(brokers.find((b) => b.toLowerCase() === seen?.toLowerCase()) ?? seen?.slice(0, 40) ?? "");
      setSkipped(found.length + positions.length - usable.length - holdings.length);
      setRows([...usable.map((t, i) => toRow(t, i)), ...holdings.map((p, i) => toPosition(p, usable.length + i))]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  const edit = (id: number, change: Partial<Row>) => setRows((now) => now!.map((r) => (r.id === id ? { ...r, ...change } : r)));
  const already = (r: Row) => (r.kind === "position" ? held.find((p) => p.symbol === r.symbol.trim().toUpperCase() && p.account.toLowerCase() === broker.trim().toLowerCase()) : undefined);
  // A holding already includes the shares from its trades, so saving both would count them twice.
  const same = (r: Row) => rows?.filter((x) => x.kind !== r.kind && x.symbol.trim() && x.symbol.trim().toUpperCase() === r.symbol.trim().toUpperCase() && !already(x)) ?? [];
  const copies = findDuplicates(rows?.filter((r) => r.kind === "trade") ?? [], logged, broker);
  const isCopy = (r: Row) => Boolean(copies.get(r.id)?.sure) && !r.again;
  const skipping = rows?.filter(isCopy).length ?? 0;
  const chosen = rows?.filter((r) => r.include && !already(r) && !isCopy(r)) ?? [];
  const twice = chosen.some((r) => same(r).some((x) => x.include)); // possible by changing a symbol after ticking

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy("Saving…");
    setError("");
    let done = 0;
    try {
      for (const r of [...chosen].sort((a, b) => a.when.localeCompare(b.when))) {
        const { symbol, side, quantity, price, currency } = r;
        const line = { account: broker, symbol: symbol.trim(), quantity, currency };
        await (r.kind === "position"
          ? api("/positions", { method: "POST", body: JSON.stringify({ ...line, average_cost: price, since }) })
          : api("/trades", { method: "POST", body: JSON.stringify({ ...line, side, price, fee: r.fee || "0", ts: new Date(r.when).toISOString(), repeat: copies.has(r.id) }) }))
          .catch((err: Error) => { throw new Error(`${symbol} wasn’t saved: ${err.message}`); });
        // Gone once saved, so trying again can't log it twice. The same shares in the other list go too.
        const twins = same(r).map((x) => x.id);
        setRows((now) => now!.filter((x) => x.id !== r.id && !twins.includes(x.id)));
        done++;
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
      if (done) {
        setSaved(`Saved ${done} ${done === 1 ? "line" : "lines"}.`);
        onSaved();
      }
      // So what was just saved, even if its answer got lost, counts as logged if a line is still here.
      api<TradeRow[]>("/trades").then(setLogged).catch(() => {});
    }
  }

  function line(r: Row) {
    const trade = r.kind === "trade";
    const before = already(r);
    const copy = copies.get(r.id);
    const on = r.include && !before && !isCopy(r);
    const others = same(r);
    const blocked = !on && others.some((x) => x.include);
    const sum = wrongSum(r);
    const field = (k: "symbol" | "quantity" | "price" | "fee" | "when") => ({ value: r[k], required: on, onChange: (e: React.ChangeEvent<HTMLInputElement>) => edit(r.id, { [k]: e.target.value, ...(k === "when" && { timed: true }) }) });
    return (
      <li key={r.id}>
        <label className="pick"><input type="checkbox" checked={on} disabled={Boolean(before) || blocked || isCopy(r)} onChange={(e) => edit(r.id, { include: e.target.checked })} />{trade ? "I’ve checked this trade" : "I’ve checked this holding"}{before && <span className="muted">You already have {num(before.quantity)} at {before.account}. Log a trade to change it.</span>}</label>
        {copy && <p className={copy.sure ? "wide" : "wide doubt"}>{copy.note}{copy.sure && (r.again ? " You chose to log it again." : <> <button type="button" className="link" onClick={() => edit(r.id, { again: true })}>It’s a different trade</button></>)}</p>}
        {!before && others.length > 0 && <p className="muted wide">{trade ? "Tick this or the holding below, not both: that would count the shares twice." : "Tick this or its trades above, not both: that would count the shares twice. Choose the holding if the screenshot doesn’t show every trade."}</p>}
        {sum !== null && <p className="wide doubt"><strong>Doesn’t add up.</strong> {num(r.quantity)} × {r.price} is {money(sum)}, but the screenshot’s total was read as {money(r.total)}. Check the quantity and price.</p>}
        <label>Symbol<input {...field("symbol")} /></label>
        {trade && <label>Side<select required={on} value={r.side} onChange={(e) => edit(r.id, { side: e.target.value })}><option value="">Choose</option><option value="BUY">Buy</option><option value="SELL">Sell</option></select></label>}
        <label>Quantity<input type="number" step="any" min="0" {...field("quantity")} /></label>
        <label>{trade ? "Price" : "Average cost"}<input type="number" step="any" min="0" {...field("price")} /></label>
        {trade && <label>Fee<input type="number" step="any" min="0" {...field("fee")} /></label>}
        <label>Currency<select required={on} value={r.currency} onChange={(e) => edit(r.id, { currency: e.target.value })}><option value="">Choose</option>{CURRENCIES.map((c) => <option key={c}>{c}</option>)}</select></label>
        {trade && <label className="when">Date and time<input type="datetime-local" {...field("when")} /></label>}
        {r.shown && <p className="muted wide">Your local time. The screenshot says {r.shown}.</p>}
      </li>
    );
  }

  return (
    <section>
      <div className="section-head"><h2>Add from a screenshot</h2></div>
      <div className="card shot">
        {shared === undefined ? <p className="muted" role="status">Loading…</p> : !shared ? <p>Reading screenshots is off. You can log trades by hand.</p> : <>
        <label>Screenshot of your filled orders or your holdings
          <input type="file" accept="image/*" disabled={Boolean(busy)} onChange={(e) => { read(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        <p className="muted">The picture is sent to Google’s Gemini AI to be read. TradeBook deletes it once it’s been read, but Google may keep it. Crop out your name and account number first.</p>
        <p className="muted">There’s a daily limit on screenshots.</p>
        </>}
        <p role="status">{busy || saved}</p>
        {error && <p className="error" role="alert">{error}</p>}
        {skipped > 0 && <p>{skipped} {skipped === 1 ? "line was" : "lines were"} left out: TradeBook only supports USD and SGD.</p>}
        {problems.length > 0 && !saved && (
          <div className="doubt">
            <strong>Gemini couldn’t read everything.</strong> Fill in the empty boxes yourself, or upload a clearer screenshot.
            <ul>{problems.map((p) => <li key={p}>{p}</li>)}</ul>
          </div>
        )}
        {rows && rows.length === 0 && !saved && <p>No completed trades or holdings found in that screenshot.</p>}
        {rows && rows.length > 0 && (
          <form onSubmit={save}>
            <p><strong>Check each line against your screenshot, fix anything that’s wrong, then tick it.</strong> Only ticked lines are saved. You can edit or delete them later in History.</p>
            {skipping > 0 && <p>{skipping} {skipping === 1 ? "trade is" : "trades are"} already in your portfolio and will be skipped.</p>}
            <label>Broker<BrokerInput value={broker} used={brokers} onChange={setBroker} /></label>
            <div className="review">
              <img src={preview} alt="The screenshot you chose" />
              <div>
                {(["trade", "position"] as const).filter((kind) => rows.some((r) => r.kind === kind)).map((kind) => (
                  <div key={kind}>
                    <h3>{kind === "trade" ? "Trades" : "Holdings"}</h3>
                    {kind === "position" && (
                      <>
                        <label>Held since<input type="date" required={chosen.some((r) => r.kind === "position")} value={since} onChange={(e) => setSince(e.target.value)} /></label>
                        <p className="muted">A rough date is fine. Dividends and this year’s profit are counted from then.</p>
                      </>
                    )}
                    <ul>{rows.filter((r) => r.kind === kind).map(line)}</ul>
                  </div>
                ))}
              </div>
            </div>
            {twice && <p className="error" role="alert">You’ve ticked a holding and its trades. Untick one, or the shares will be counted twice.</p>}
            <button type="submit" disabled={Boolean(busy) || chosen.length === 0 || twice}>Save {chosen.length} {chosen.length === 1 ? "line" : "lines"}</button>
          </form>
        )}
        <button type="button" className="secondary" onClick={onClose}>Close</button>
      </div>
    </section>
  );
}
