"use client";
// design-system/components/ChipField/README.md
// A labelled list of one to five short values: chips with an × and the
// AddField input under them. Used by the v2 onboarding's main expertise.
import { useState } from "react";
import { AddField } from "./AddField";
import { ValueChip } from "./Chip";

export function ChipField({
  label,
  values,
  onChange,
  placeholder,
  helper,
  max = 5,
  maxLength = 60,
}: {
  label: string;
  values: string[];
  onChange: (values: string[]) => void;
  placeholder: string;
  helper?: string;
  max?: number;
  maxLength?: number;
}) {
  const [error, setError] = useState("");
  const full = values.length >= max;

  function add(value: string): boolean {
    const item = value.trim();
    if (!item) return false;
    if (item.length > maxLength) {
      setError(`Use at most ${maxLength} characters.`);
      return false;
    }
    if (values.some((current) => current.toLowerCase() === item.toLowerCase())) {
      setError("That one is already there.");
      return false;
    }
    if (full) {
      setError(`At most ${max}.`);
      return false;
    }
    onChange([...values, item]);
    setError("");
    return true;
  }

  return (
    <div className="flex flex-col gap-2">
      <p className="label m-0 text-ink">{label}</p>
      {values.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {values.map((value) => (
            <ValueChip
              key={value}
              label={value}
              onRemove={() => onChange(values.filter((current) => current !== value))}
            />
          ))}
        </div>
      )}
      {!full && (
        <AddField placeholder={placeholder} minLength={1} maxLength={maxLength} onAdd={add} />
      )}
      {error ? (
        <p className="error-text m-0 text-danger-text">{error}</p>
      ) : helper ? (
        <p className="caption m-0 text-text-muted">{helper}</p>
      ) : null}
    </div>
  );
}
