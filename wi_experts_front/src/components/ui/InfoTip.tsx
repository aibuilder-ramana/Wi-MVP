"use client";
// design-system/components/InfoTip/README.md
// A small ⓘ button that shows a short explanation on tap (mobile has no
// hover). Closes on a second tap, outside tap or Escape.
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { InfoIcon } from "./icons";

export function InfoTip({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <span ref={ref} className="relative inline-flex">
      <button
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-describedby={open ? id : undefined}
        onClick={() => setOpen((o) => !o)}
        className="inline-flex min-h-touch min-w-touch items-center justify-center text-text-muted hover:text-ink"
      >
        <InfoIcon size={18} />
      </button>
      {open && (
        <span
          id={id}
          role="tooltip"
          className="callout-text absolute top-full left-1/2 z-10 w-60 -translate-x-1/2 rounded-md bg-ink px-3 py-2 text-white shadow-card animate-[wiPop_0.2s_ease-out]"
        >
          {children}
        </span>
      )}
    </span>
  );
}
