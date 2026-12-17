// design-system/components/Sheet/README.md
// A bottom sheet (the modal of the app: "Consultations"); a centred dialog on a wide screen. Built on the native
// <dialog>: focus is trapped inside, the page behind is inert, Escape closes.
"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";
import { CloseIcon } from "./icons";

export function Sheet({
  open,
  onClose,
  title,
  children,
  closeLabel = "Close",
}: {
  open: boolean;
  onClose: () => void;
  /** Visible title; also the dialog's accessible name. */
  title: string;
  children: ReactNode;
  closeLabel?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      // Escape and the native close both end up here.
      onClose={onClose}
      // A click on the dialog box itself (not its content) is a click on the backdrop.
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
      className="m-0 mx-auto mt-auto max-h-11/12 w-full max-w-screen-mobile overflow-hidden rounded-t-xl border-0 bg-surface-card p-0 text-ink backdrop:bg-scrim open:animate-[wiPop_0.3s_ease-out] lg:my-auto lg:max-h-[80dvh] lg:max-w-[520px] lg:rounded-xl lg:shadow-card"
    >
      <div className="flex max-h-full flex-col">
        <div className="flex items-center gap-2 border-b border-border-subtle py-1 pr-2 pl-5">
          <h2 id={titleId} className="h3 m-0 flex-1 text-ink">
            {title}
          </h2>
          <button
            type="button"
            aria-label={closeLabel}
            onClick={onClose}
            className="inline-flex min-h-touch min-w-touch items-center justify-center rounded-full text-ink hover:bg-tint-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
          >
            <CloseIcon />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 pt-5 pb-safe-6">{children}</div>
      </div>
    </dialog>
  );
}
