"use client";
// design-system/components/PriceRow/README.md
// One line of a price list: a checkbox (offer it or not), what it is
// ("30 min"), and its price, editable in place. Off = greyed, showing the
// suggested price so the expert sees what they'd charge.
import { useId } from "react";
import { CheckIcon, PencilIcon } from "./icons";
import { cn } from "./cn";

type PriceRowProps = {
  label: string;
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  currency: string;
  amount: number;
  onAmountChange: (amount: number) => void;
  format: (amount: number) => string;
  maxDigits?: number;
  error?: string;
};

export function PriceRow({
  label,
  checked,
  onCheckedChange,
  currency,
  amount,
  onAmountChange,
  format,
  maxDigits = 6,
  error,
}: PriceRowProps) {
  const id = useId();
  const priceId = `${id}-price`;
  const errorId = `${id}-error`;

  return (
    <div className="flex flex-col gap-1 py-3">
      <div className="flex items-center gap-3">
        <label htmlFor={id} className="flex min-h-touch flex-1 cursor-pointer items-center gap-3">
          <input
            id={id}
            type="checkbox"
            checked={checked}
            onChange={(e) => onCheckedChange(e.target.checked)}
            className="peer sr-only"
          />
          <span
            aria-hidden="true"
            className={cn(
              "inline-flex size-6 shrink-0 items-center justify-center rounded-sm peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-brand-blue",
              checked ? "bg-brand-blue text-white" : "border-emphasis border-border-control bg-surface-card",
            )}
          >
            {checked && <CheckIcon size={16} strokeWidth={3} />}
          </span>
          <span className={cn("label", checked ? "text-ink" : "text-text-muted")}>{label}</span>
        </label>

        {checked ? (
          <label
            htmlFor={priceId}
            className={cn(
              "flex h-11 w-36 shrink-0 cursor-text items-center gap-1 rounded-md border bg-surface-card px-3 focus-within:outline-2 focus-within:outline-brand-blue",
              error ? "border-danger-text" : "border-border-control",
            )}
          >
            <span className="h3 text-ink">{currency}</span>
            <input
              id={priceId}
              inputMode="numeric"
              autoComplete="off"
              aria-label={`Price for ${label}`}
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? errorId : undefined}
              value={amount ? format(amount) : ""}
              placeholder="0"
              onChange={(e) => onAmountChange(Number(e.target.value.replace(/\D/g, "").slice(0, maxDigits)) || 0)}
              className="h3 w-full min-w-0 bg-transparent text-ink tabular-nums outline-none placeholder:text-text-muted"
            />
            <PencilIcon size={16} className="shrink-0 text-brand-blue" />
          </label>
        ) : (
          <span className="h3 w-36 shrink-0 px-3 text-text-muted tabular-nums">
            {currency} {format(amount)}
          </span>
        )}
      </div>
      {error && (
        <p id={errorId} className="error-text m-0 pl-9 text-danger-text">
          {error}
        </p>
      )}
    </div>
  );
}
