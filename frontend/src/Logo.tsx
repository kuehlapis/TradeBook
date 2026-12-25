import { useState, useSyncExternalStore } from "react";
import { api } from "./api";

// Asked for once per visit, however many logos are on the page.
let logoKey: string | null = null;
let asked = false;
const waiting = new Set<() => void>();
function onKey(notify: () => void) {
  waiting.add(notify);
  if (!asked) {
    asked = true;
    api<{ logo_key: string | null }>("/config").then((c) => { logoKey = c.logo_key; waiting.forEach((tell) => tell()); }).catch(() => {});
  }
  return () => { waiting.delete(notify); };
}
const useLogoKey = () => useSyncExternalStore(onKey, () => logoKey);

// Decorative: the name is always beside it. The first letter shows until the logo loads, or if there is none.
export function Logo({ symbol, name }: { symbol: string; name: string }) {
  const key = useLogoKey();
  const [failed, setFailed] = useState("");
  const path = symbol.startsWith("^") ? `index/${encodeURIComponent(symbol.slice(1))}` : `ticker/${encodeURIComponent(symbol)}`;
  return (
    <span className="logo" aria-hidden="true">
      {name.charAt(0).toUpperCase()}
      {key && failed !== symbol && <img src={`https://img.logo.dev/${path}?${new URLSearchParams({ token: key, size: "28", retina: "true", format: "webp", fallback: "404" })}`} alt="" width="28" height="28" loading="lazy" onError={() => setFailed(symbol)} />}
    </span>
  );
}

// Logo.dev's free plan asks for this link on a page anyone can open.
export function LogoCredit() {
  return useLogoKey() && <footer className="wrap muted credit"><a href="https://logo.dev" target="_blank" rel="noopener">Logos provided by Logo.dev</a></footer>;
}
