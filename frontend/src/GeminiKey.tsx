import { useEffect, useState } from "react";
import { api } from "./api";

// The user’s own Gemini key lives in this browser only: until they sign out or remove it, or until the tab closes if they untick the box.
const KEY = "gemini-key";
const stores = () => [sessionStorage, localStorage];
export function savedKey(): string {
  try {
    return stores().map((s) => s.getItem(KEY)).find(Boolean) ?? "";
  } catch {
    return ""; // storage is blocked
  }
}
export function forgetKey() {
  try {
    stores().forEach((s) => s.removeItem(KEY));
  } catch {
    // storage is blocked, so nothing was kept
  }
}

export function KeyForm({ onSave }: { onSave: (key: string) => void }) {
  const [key, setKey] = useState("");
  const [keep, setKeep] = useState(true);
  function submit(e: React.FormEvent) {
    e.preventDefault();
    forgetKey();
    try {
      (keep ? localStorage : sessionStorage).setItem(KEY, key.trim());
    } catch {
      // storage is blocked: it still works until the form closes
    }
    onSave(key.trim());
  }
  return (
    <form className="stack" onSubmit={submit}>
      <p>Screenshots are read by Google’s Gemini AI, using your own key. <a className="more" href="https://aistudio.google.com/apikey" target="_blank" rel="noopener noreferrer">Get a key from Google AI Studio</a></p>
      <label>Your Gemini API key<input type="password" required minLength={10} maxLength={200} pattern="\s*[\w.\-]+\s*" title="Letters, numbers, dots, dashes and underscores" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} /></label>
      <label className="pick"><input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} />Remember it on this device until I sign out (untick on a shared computer)</label>
      <p className="muted">It stays in your browser. TradeBook passes it to Google with each screenshot and never saves it. Google may charge you for use, and on its free plan people at Google may see your pictures.</p>
      <button type="submit">Use this key</button>
    </form>
  );
}

export function GeminiKey() {
  const [key, setKey] = useState(savedKey);
  if (!key) return <KeyForm onSave={setKey} />;
  return (
    <>
      <p role="status">Your key ending in {key.slice(-4)} is set up in this browser. It’s used to read trades from screenshots.</p>
      <button type="button" className="secondary" onClick={() => { forgetKey(); setKey(""); }}>Remove or change key</button>
    </>
  );
}

// Shown after signing in, until they add a key or say no. Not needed where the site has a key for everyone.
export function KeyPrompt({ userId }: { userId: number }) {
  const no = `no-key-prompt-${userId}`;
  const [show, setShow] = useState(false);
  useEffect(() => {
    let current = true;
    try {
      if (savedKey() || localStorage.getItem(no)) return;
    } catch {
      return; // storage is blocked, so "Not now" could never be remembered
    }
    api<{ shared: boolean }>("/screenshots").then((r) => current && setShow(!r.shared)).catch(() => {});
    return () => { current = false; };
  }, [no]);
  if (!show) return null;
  return (
    <section className="card key-prompt" aria-label="Set up screenshot upload">
      <p><strong>Want to add trades from a screenshot?</strong><br />You’ll need your own Gemini API key from Google. You can also log trades by hand without one.</p>
      <div className="actions">
        <a className="button" href="#/profile/settings">Add API key</a>
        <button type="button" className="secondary" onClick={() => { localStorage.setItem(no, "1"); setShow(false); }}>Not now</button>
      </div>
    </section>
  );
}
