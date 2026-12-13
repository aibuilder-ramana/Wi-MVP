"use client";
// design-system/components/AddField/README.md
// One-line input to add an item to a list (expertise, topics). On mobile
// there's no obvious "Enter", so a + button sits inside the field on the
// right: off until the text has 3 characters, then brand-blue. Enter works too.
import { useId, useState, type KeyboardEvent } from "react";
import { PlusIcon } from "./icons";
import { cn } from "./cn";

type AddFieldProps = {
  /** Says what to type; also the accessible name (there's no visible label). */
  placeholder: string;
  /** Return false to keep the text (e.g. it was rejected). */
  onAdd: (value: string) => boolean | void;
  /** Called on Escape, or when the field loses focus while empty. */
  onCancel?: () => void;
  minLength?: number;
  maxLength?: number;
  autoFocus?: boolean;
  /** "numeric" for minutes, amounts. */
  inputMode?: "text" | "numeric";
};

export function AddField({
  placeholder,
  onAdd,
  onCancel,
  minLength = 3,
  maxLength = 40,
  autoFocus,
  inputMode = "text",
}: AddFieldProps) {
  const id = useId();
  const [value, setValue] = useState("");
  const ready = value.trim().length >= minLength;

  function add() {
    if (!ready) return;
    if (onAdd(value.trim()) !== false) setValue("");
  }

  function onKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      add();
    } else if (e.key === "Escape") {
      onCancel?.();
    }
  }

  return (
    <div className="flex h-input items-center gap-2 rounded-md border border-border-control bg-surface-card pr-1 pl-3.5 focus-within:outline-2 focus-within:outline-brand-blue">
      <label htmlFor={id} className="sr-only">
        {placeholder}
      </label>
      <input
        id={id}
        autoFocus={autoFocus}
        value={value}
        maxLength={maxLength}
        placeholder={placeholder}
        enterKeyHint="done"
        inputMode={inputMode}
        onChange={(e) => setValue(inputMode === "numeric" ? e.target.value.replace(/\D/g, "") : e.target.value)}
        onKeyDown={onKey}
        onBlur={() => !value.trim() && onCancel?.()}
        className="h-full w-full min-w-0 bg-transparent text-base text-ink outline-none placeholder:text-text-muted"
      />
      <button
        type="button"
        aria-label={placeholder}
        disabled={!ready}
        // Keep the keyboard open: don't steal focus from the input.
        onPointerDown={(e) => e.preventDefault()}
        onClick={add}
        className={cn(
          "inline-flex min-h-touch min-w-touch shrink-0 items-center justify-center rounded-md transition-colors",
          ready ? "bg-brand-blue text-white" : "cursor-not-allowed bg-disabled-fill text-disabled-ink",
        )}
      >
        <PlusIcon size={20} />
      </button>
    </div>
  );
}
