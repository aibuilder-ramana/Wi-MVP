"use client";
// design-system/components/ConsultationRow/README.md
// One consultation of the expert: duration and price. In the Consultations sheet the row opens downwards
// ("Book 45 min" with Cancel / OK, one row open at a time); on the profile it is a plain line.
import { useId } from "react";
import { Button } from "./Button";
import { ChevronRightIcon } from "./icons";
import { cn } from "./cn";

type ConsultationRowProps = {
  /** "45 min". */
  duration: string;
  /** Already formatted: "₹1,500", "$40". */
  price: string;
  /** Sheet rows: whether this row is the open one. Leave out `onToggle` for a plain (profile) row. */
  expanded?: boolean;
  onToggle?: () => void;
  onCancel?: () => void;
  onConfirm?: () => void;
};

export function ConsultationRow({ duration, price, expanded = false, onToggle, onCancel, onConfirm }: ConsultationRowProps) {
  const panelId = useId();

  if (!onToggle) {
    return (
      <div className="flex min-h-touch items-center justify-between rounded-xl border border-border-subtle bg-surface-card px-4">
        <span className="label text-ink">{duration}</span>
        <span className="label text-ink tabular-nums">{price}</span>
      </div>
    );
  }

  return (
    <div className={cn("rounded-xl border bg-surface-card", expanded ? "border-brand-blue" : "border-border-subtle")}>
      <button
        type="button"
        aria-expanded={expanded}
        aria-controls={expanded ? panelId : undefined}
        onClick={onToggle}
        className="flex min-h-touch w-full items-center justify-between gap-2 rounded-xl px-4 text-left text-ink focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-blue"
      >
        <span className="label">{duration}</span>
        <span className="label flex items-center gap-2 tabular-nums">
          {price}
          <ChevronRightIcon size={18} className={cn("text-text-muted transition-transform", expanded && "rotate-90")} />
        </span>
      </button>
      {expanded && (
        <div id={panelId} className="flex flex-col gap-3 border-t border-border-subtle p-4 animate-[wiPop_0.2s_ease-out]">
          <p className="label m-0 text-ink">Book {duration}</p>
          <div className="flex gap-3">
            <Button variant="secondary" size="compact" onClick={onCancel}>
              Cancel
            </Button>
            <Button size="compact" onClick={onConfirm}>
              OK
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
