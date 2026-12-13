"use client";
// design-system/components/PhoneField/README.md
// Country code in its own box (a native <select> under a styled face, so the
// phone's own picker opens) + the number, formatted as it's typed.
import { useId } from "react";
import { countries, nationalDigits, type Country, type CountryId } from "@/lib/onboarding/phone";
import { ChevronDownIcon } from "./icons";
import { cn } from "./cn";

type PhoneFieldProps = {
  label?: string;
  country: Country;
  onCountryChange: (id: CountryId) => void;
  /** Digits only, without the country code. */
  digits: string;
  onDigitsChange: (digits: string) => void;
  error?: string;
  autoFocus?: boolean;
};

export function PhoneField({
  label = "Mobile number",
  country,
  onCountryChange,
  digits,
  onDigitsChange,
  error,
  autoFocus,
}: PhoneFieldProps) {
  const id = useId();
  const errorId = `${id}-error`;

  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={id} className="label text-ink">
        {label}
      </label>
      <div className="flex gap-2">
        <div className="relative flex h-input shrink-0 items-center gap-1.5 rounded-md border border-border-control bg-surface-card pr-2.5 pl-3 text-base text-ink focus-within:outline-2 focus-within:outline-brand-blue">
          <span className="tag rounded-sm bg-tint-blue px-1.5 py-0.5 text-text-chip">{country.code}</span>
          {country.dial}
          <ChevronDownIcon size={14} className="text-text-secondary" />
          <select
            aria-label={`Country code: ${country.name}, ${country.dial}`}
            value={country.id}
            onChange={(e) => onCountryChange(e.target.value as CountryId)}
            className="absolute inset-0 cursor-pointer opacity-0"
          >
            {countries.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name} ({c.dial})
              </option>
            ))}
          </select>
        </div>
        <div
          className={cn(
            "flex h-input min-w-0 flex-1 items-center rounded-md border bg-surface-card px-3.5 focus-within:outline-2 focus-within:outline-brand-blue",
            error ? "border-danger-text" : "border-border-control",
          )}
        >
          <input
            id={id}
            type="tel"
            inputMode="numeric"
            autoComplete="tel-national"
            autoFocus={autoFocus}
            placeholder={country.example}
            value={country.format(digits)}
            onChange={(e) => onDigitsChange(nationalDigits(e.target.value, country))}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
            className="h-full w-full min-w-0 bg-transparent text-base text-ink tabular-nums outline-none placeholder:text-text-muted"
          />
        </div>
      </div>
      {error && (
        <p id={errorId} className="error-text m-0 text-danger-text">
          {error}
        </p>
      )}
    </div>
  );
}
