import { useCallback } from "react";

const SHOWN_MS = 4000;

// A short message at the top right, which goes away by itself. A popover, so that it also shows over an open dialog.
export function Toast({ text, onGone }: { text: string; onGone: () => void }) {
  const show = useCallback((box: HTMLDivElement) => {
    box.showPopover?.();
    const timer = setTimeout(onGone, SHOWN_MS);
    return () => clearTimeout(timer);
  }, [onGone]);
  return <div className="toast" popover="manual" role="status" ref={show}>{text}</div>;
}
