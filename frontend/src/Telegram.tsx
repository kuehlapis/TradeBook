import { useCallback, useState } from "react";
import { api, useLoad } from "./api";

export function Telegram() {
  const { data: status, error: unloaded, reload } = useLoad("telegram", () => api<{ available: boolean; connected: boolean }>("/telegram"));
  // They come back here from Telegram.
  const onReturn = useCallback(() => {
    window.addEventListener("focus", reload);
    return () => window.removeEventListener("focus", reload);
  }, [reload]);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setError] = useState("");
  const error = failed || unloaded;

  async function change(method: "POST" | "DELETE") {
    setBusy(true);
    setError("");
    try {
      setUrl((await api<{ url?: string }>("/telegram", { method })).url ?? "");
      await reload();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }
  return (
    <section className="stack" ref={onReturn}>
      <h2>Telegram</h2>
      {error && <p className="error" role="alert">{error}</p>}
      {!status ? !error && <p className="muted" role="status">Loading…</p>
        : status.connected ? (
          <>
            <p role="status">Connected. Send /portfolio, /price, /dividends, /events or /news to the TradeBook bot. To log trades, send /upload, then a screenshot or PDF of your filled orders or holdings.</p>
            <button type="button" className="secondary" disabled={busy} onClick={() => change("DELETE")}>Disconnect</button>
          </>
        ) : !status.available ? <p>The Telegram bot isn’t set up on this site yet.</p> : (
          <>
            <p>Ask the TradeBook bot about your portfolio, prices, dividends, market holidays and news. You can also send it a screenshot or PDF of your trades, then check and save them here. The bot can add stocks to your watchlist, but it can’t add or change trades.</p>
            <p className="muted">What it shows you, and any file you send, passes through Telegram and stays in that chat. Files are also sent whole to Google’s Gemini AI to be read, with any personal details in them.</p>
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
