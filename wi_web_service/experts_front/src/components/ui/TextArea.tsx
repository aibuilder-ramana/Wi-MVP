"use client";
// Multi-line sibling of TextField (design-system/components/TextField/README.md):
// same border, radius, 16px ink text. The label is always present for
// assistive tech; `hideLabel` only hides it visually when the design shows the
// question elsewhere on the screen.
import { useId, type TextareaHTMLAttributes } from "react";
import { cn } from "./cn";

type TextAreaProps = TextareaHTMLAttributes<HTMLTextAreaElement> & {
  label: string;
  hideLabel?: boolean;
  helper?: string;
};

export function TextArea({ label, hideLabel, helper, id, className, rows = 5, ...rest }: TextAreaProps) {
  const autoId = useId();
  const inputId = id ?? autoId;
  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <label htmlFor={inputId} className={hideLabel ? "sr-only" : "label text-ink"}>
        {label}
      </label>
      <textarea
        id={inputId}
        rows={rows}
        aria-describedby={helper ? `${inputId}-note` : undefined}
        className="w-full resize-none rounded-md border border-border-control bg-surface-card px-3.5 py-3 text-base leading-normal text-ink outline-none placeholder:text-text-muted focus:outline-2 focus:outline-brand-blue"
        {...rest}
      />
      {helper && (
        <p id={`${inputId}-note`} className="caption m-0 text-text-muted">
          {helper}
        </p>
      )}
    </div>
  );
}
