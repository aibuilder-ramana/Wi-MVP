"use client";
// design-system/components/OtpInput/README.md
// Six boxes over ONE real input, so SMS auto-read and typing both work.
// Digits show as they're typed (a one-time code isn't a password).
import { useId, useState } from "react";
import { cn } from "./cn";

type OtpInputProps = {
  value: string;
  onChange: (value: string) => void;
  length?: number;
  label?: string;
  autoFocus?: boolean;
};

export function OtpInput({
  value,
  onChange,
  length = 6,
  label = "Verification code",
  autoFocus,
}: OtpInputProps) {
  const id = useId();
  const [focused, setFocused] = useState(false);

  return (
    <div className="relative">
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <div className="flex justify-between gap-2" aria-hidden="true">
        {Array.from({ length }, (_, i) => {
          const filled = i < value.length;
          const isNext = i === value.length && focused;
          return (
            <span
              key={i}
              className={cn(
                "flex h-14 flex-1 items-center justify-center rounded-md bg-surface-card",
                filled || isNext
                  ? "border-emphasis border-brand-blue"
                  : "border border-border-control",
              )}
            >
              {filled && <span className="h2 text-ink tabular-nums animate-[wiShow_0.2s_ease-out]">{value[i]}</span>}
            </span>
          );
        })}
      </div>
      <input
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value.replace(/\D/g, "").slice(0, length))}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        autoComplete="one-time-code"
        inputMode="numeric"
        pattern="[0-9]*"
        maxLength={length}
        autoFocus={autoFocus}
        className="absolute inset-0 h-full w-full cursor-text opacity-0"
      />
    </div>
  );
}
