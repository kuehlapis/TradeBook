import { useId, type ReactNode } from "react";

function show(box: HTMLDialogElement) {
  box.showModal();
  box.querySelector<HTMLElement>("[data-autofocus]")?.focus();
  return () => box.close(); // however it goes away, the focus returns to the button that opened it
}

// Floats over the page, which can't be used until it closes. warning: asked first, when closing would lose something.
// closeLabel: when closing only hides it.
export function Dialog({ title, warning, closeLabel = "Close", onClose, children }: { title: string; warning?: string; closeLabel?: string; onClose: () => void; children: ReactNode }) {
  const id = useId();
  const leave = (box: HTMLDialogElement) => { if (!warning || window.confirm(warning)) box.close(); };
  return (
    <dialog
      ref={show}
      aria-labelledby={id}
      onCancel={(e) => { if (e.target === e.currentTarget) { e.preventDefault(); leave(e.currentTarget); } }} // Escape. A file picker's own cancel also arrives here
      onClose={(e) => { if (!e.currentTarget.open) onClose(); }} // open again: React’s development mode closes and reopens it once
    >
      <div className="section-head">
        <h2 id={id}>{title}</h2>
        <button type="button" className="secondary" onClick={(e) => leave(e.currentTarget.closest("dialog")!)}>{closeLabel}</button>
      </div>
      {children}
    </dialog>
  );
}
