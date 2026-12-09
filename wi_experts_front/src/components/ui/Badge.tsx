// design-system/components/Badge/README.md
// Never more than two badges on one item.
import type { ReactNode } from "react";
import { AwardIcon, CheckIcon } from "./icons";
import { cn } from "./cn";

type BadgeVariant = "required" | "optional" | "ai" | "verified" | "credential" | "new" | "canceled";

const styles: Record<BadgeVariant, string> = {
  required: "bg-tint-blue text-brand-blue",
  // "Neutral grey": disabled-fill is the system's only neutral grey fill.
  optional: "bg-disabled-fill text-text-secondary",
  ai: "bg-ai-tint text-ai-ink",
  // Only after identity verification really passed.
  verified: "border border-success-border bg-success-tint text-success-ink",
  // A professional registration Wi checked ("Registered doctor · NMC").
  credential: "border border-border-info bg-tint-blue-soft text-ink-strong-blue",
  // A consultation the expert has not opened yet ("New").
  new: "bg-brand-blue text-white",
  // A consultation that was canceled ("Canceled").
  canceled: "bg-disabled-fill text-text-secondary",
};

export function Badge({
  variant,
  children,
  icon,
}: {
  variant: BadgeVariant;
  children: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <span
      className={cn(
        "tag inline-flex items-center gap-1 rounded-pill px-2 py-0.5 whitespace-nowrap",
        styles[variant],
      )}
    >
      {variant === "credential" && !icon ? (
        <AwardIcon size={14} className="text-brand-blue" />
      ) : variant === "verified" && !icon ? (
        <span className="inline-flex size-3.5 items-center justify-center rounded-full bg-success text-white">
          <CheckIcon size={10} strokeWidth={3} />
        </span>
      ) : (
        icon
      )}
      {children}
    </span>
  );
}
