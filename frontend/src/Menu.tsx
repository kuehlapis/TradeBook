import { useEffect, useRef, type ReactNode } from "react";

// A toolbar button that opens a list. It closes on a click elsewhere, on Escape, and after a choice unless `keepOpen`.
export function Menu({ label, name, keepOpen = false, children }: { label: string; name: string; keepOpen?: boolean; children: ReactNode }) {
  const box = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const away = (e: PointerEvent) => { if (!box.current!.contains(e.target as Node)) box.current!.open = false; };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, []);
  const close = () => {
    box.current!.open = false;
    box.current!.querySelector("summary")!.focus();
  };
  return (
    <details
      className="menu"
      ref={box}
      onKeyDown={(e) => { if (e.key === "Escape" && box.current!.open) { e.preventDefault(); close(); } }}
      onBlur={(e) => { if (e.relatedTarget && !box.current!.contains(e.relatedTarget)) box.current!.open = false; }}
    >
      <summary aria-label={`${name}: ${label}`}>
        {label}
        <svg width="10" height="6" viewBox="0 0 10 6" aria-hidden="true"><path d="M1 1l4 4 4-4" /></svg>
      </summary>
      <div className="options" role="group" aria-label={name} onClick={(e) => { if (!keepOpen && (e.target as Element).closest("button")) close(); }}>{children}</div>
    </details>
  );
}

export function Option({ on, onPick, children }: { on: boolean; onPick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={on} onClick={onPick}>
      <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">{on && <path d="M2 7.5l3.5 3.5L12 3.5" />}</svg>
      {children}
    </button>
  );
}
