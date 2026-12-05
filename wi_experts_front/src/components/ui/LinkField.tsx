"use client";
// design-system/components/LinkField/README.md
// A highlighted card for pasting a link (LinkedIn profile URL): label, link
// icon, a green tick once the link is valid, inline error otherwise.
import { useId } from "react";
import { CheckIcon, LinkIcon } from "./icons";
import { cn } from "./cn";

export function LinkField({
  label,
  placeholder,
  value,
  onChange,
  onBlur,
  valid,
  error,
}: {
  label: string;
  placeholder?: string;
  value: string;
  onChange: (value: string) => void;
  onBlur?: () => void;
  valid: boolean;
  error?: string;
}) {
  const id = useId();
  const errorId = `${id}-error`;
  const typing = value.trim() !== "";

  return (
    <div className="flex flex-col gap-2.5 rounded-xl border-emphasis border-border-selected bg-tint-selected p-4">
      <label htmlFor={id} className="label text-ink">
        {label}
      </label>
      <div
        className={cn(
          "flex h-input items-center gap-2 rounded-md bg-surface-card px-3 focus-within:outline-2 focus-within:outline-brand-blue",
          error
            ? "border border-danger-text"
            : typing
              ? "border-emphasis border-brand-blue"
              : "border border-border-control",
        )}
      >
        <LinkIcon size={18} className="shrink-0 text-brand-blue" />
        <input
          id={id}
          type="url"
          inputMode="url"
          autoComplete="url"
          autoCapitalize="none"
          spellCheck={false}
          placeholder={placeholder}
          value={value}
          maxLength={200}
          onChange={(e) => onChange(e.target.value)}
          onBlur={onBlur}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          className="h-full w-full min-w-0 bg-transparent text-base text-ink outline-none placeholder:text-text-muted"
        />
        {valid && (
          <span
            role="img"
            aria-label="Valid link"
            className="inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-success text-white animate-[wiShow_0.3s_ease-out]"
          >
            <CheckIcon size={14} strokeWidth={3} />
          </span>
        )}
      </div>
      {error && (
        <p id={errorId} className="error-text m-0 text-danger-text">
          {error}
        </p>
      )}
    </div>
  );
}
