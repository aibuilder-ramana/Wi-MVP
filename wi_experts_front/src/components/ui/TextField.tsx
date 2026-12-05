"use client";
// design-system/components/TextField/README.md
import { useId, type InputHTMLAttributes, type ReactNode } from "react";
import { cn } from "./cn";

type TextFieldProps = Omit<InputHTMLAttributes<HTMLInputElement>, "prefix"> & {
  label: string;
  helper?: string;
  /** Written as what's wrong ("Account numbers don't match"). */
  error?: string;
  /** Country code, ₹… Sits inside the field, never in the placeholder. */
  prefix?: ReactNode;
  autofilled?: boolean;
};

export function TextField({
  label,
  helper,
  error,
  prefix,
  autofilled,
  id,
  className,
  ...rest
}: TextFieldProps) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const noteId = `${inputId}-note`;

  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <label htmlFor={inputId} className="label text-ink">
        {label}
      </label>
      <div
        className={cn(
          "flex h-input items-center gap-2 rounded-md border px-3.5 focus-within:outline-2 focus-within:outline-brand-blue",
          error ? "border-danger-text" : "border-border-control",
          autofilled ? "bg-autofill" : "bg-surface-card",
        )}
      >
        {prefix && <span className="shrink-0 text-base text-text-secondary">{prefix}</span>}
        <input
          id={inputId}
          aria-invalid={error ? true : undefined}
          aria-describedby={error || helper ? noteId : undefined}
          className="h-full w-full min-w-0 bg-transparent text-base text-ink outline-none placeholder:text-text-muted"
          {...rest}
        />
      </div>
      {error ? (
        <p id={noteId} className="error-text m-0 text-danger-text">
          {error}
        </p>
      ) : helper ? (
        <p id={noteId} className="caption m-0 text-text-muted">
          {helper}
        </p>
      ) : null}
    </div>
  );
}
