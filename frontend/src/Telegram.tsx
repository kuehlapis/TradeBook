import { useCallback, useEffect, useState } from "react";
import { api } from "./api";

export function Telegram() {
  const [status, setStatus] = useState<{ available: boolean; connected: boolean } | null>(null);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(() => api<{ available: boolean; connected: boolean }>("/telegram").then(setStatus).catch((e: Error) => setError(e.message)), []);
  useEffect(() => {
    load();
    window.addEventListener("focus", load); // they come back here from Telegram
    return () => window.removeEventListener("focus", load);
  }, [load]);

  async function change(method: "POST" | "DELETE") {
    setBusy(true);
    setError("");
    try {
      setUrl((await api<{ url?: string }>("/telegram", { method })).url ?? "");
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }
  return (
    <section className="stack">
      <h2>Telegram</h2>
      {error && <p className="error" role="alert">{error}</p>}
      {!status ? !error && <p className="muted" role="status">Loading…</p>
        : status.connected ? (
          <>
            <p role="status">Connected. Send /portfolio, /price, /dividends or /news to the TradeBook bot.</p>
            <button type="button" className="secondary" disabled={busy} onClick={() => change("DELETE")}>Disconnect</button>
          </>
        ) : !status.available ? <p>The Telegram bot isn’t set up on this site yet.</p> : (
          <>
            <p>Ask the TradeBook bot about your portfolio, prices, dividends and news. It can only read: it can’t add or change trades.</p>
            <p className="muted">What it shows you, including your holdings, passes through Telegram and stays in that chat.</p>
            {url ? (
              <>
                <a className="button" href={url} target="_blank" rel="noopener noreferrer">Open Telegram</a>
                <p className="muted" role="status">Then press Start. The link works once, for 10 minutes. Don’t share it.</p>
              </>
            ) : <button type="button" disabled={busy} onClick={() => change("POST")}>Connect Telegram</button>}
          </>
        )}
    </section>
  );
}
