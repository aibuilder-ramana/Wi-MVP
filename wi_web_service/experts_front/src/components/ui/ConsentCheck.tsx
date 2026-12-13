"use client";
// design-system/components/ConsentCheck/README.md
// One whole-row checkbox for terms and privacy: the row is the tap target,
// the box is native (keyboard and screen readers work as expected).
import { useId, type ReactNode } from "react";
import { cn } from "./cn";

export function ConsentCheck({
  checked,
  onChange,
  children,
  id,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  children: ReactNode;
  id?: string;
}) {
  const autoId = useId();
  const inputId = id ?? autoId;
  return (
    <label
      htmlFor={inputId}
      className={cn(
        "flex cursor-pointer items-start gap-3 rounded-xl border p-4",
        checked ? "border-emphasis border-brand-blue bg-tint-selected" : "border-border-subtle bg-surface-card",
      )}
    >
      <input
        id={inputId}
        type="checkbox"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="mt-0.5 size-5 shrink-0 accent-brand-blue"
      />
      <span className="body m-0 text-text-secondary">{children}</span>
    </label>
  );
}
