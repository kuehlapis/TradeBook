import type { ReactNode } from "react";

// For a ref: calls `leave` on a press anywhere outside the element, for as long as it is on the page.
export function onPressAway(box: HTMLElement, leave: () => void) {
  const away = (e: PointerEvent) => { if (!box.contains(e.target as Node)) leave(); };
  document.addEventListener("pointerdown", away);
  return () => document.removeEventListener("pointerdown", away);
}

const closeOnPressAway = (box: HTMLDetailsElement) => onPressAway(box, () => { box.open = false; });
function close(box: HTMLDetailsElement) {
  box.open = false;
  box.querySelector("summary")!.focus();
}

// A toolbar button that opens a list, or an "i" that opens a note when there is no label. It closes on a click elsewhere, on Escape, and after a choice unless `keepOpen`.
export function Menu({ label, name, keepOpen = false, children }: { label?: string; name: string; keepOpen?: boolean; children: ReactNode }) {
  return (
    <details
      className={label ? "menu" : "menu info"}
      ref={closeOnPressAway}
      onKeyDown={(e) => { if (e.key === "Escape" && e.currentTarget.open) { e.preventDefault(); close(e.currentTarget); } }}
      onBlur={(e) => { if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false; }}
    >
      <summary aria-label={label ? `${name}: ${label}` : name}>
        {label}
        {label
          ? <svg width="10" height="6" viewBox="0 0 10 6" aria-hidden="true"><path d="M1 1l4 4 4-4" /></svg>
          : <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><circle cx="11" cy="11" r="9" /><path d="M11 10v5M11 6.8v.2" /></svg>}
      </summary>
      <div className="options" role="group" aria-label={name} onClick={(e) => { if (!keepOpen && (e.target as Element).closest("button")) close(e.currentTarget.closest("details")!); }}>{children}</div>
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
