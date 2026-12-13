// design-system/components/Callout/README.md
// At most one callout per screen, usually at the end of the content.
import type { ReactNode } from "react";
import { InfoIcon, ShieldIcon } from "./icons";
import { cn } from "./cn";

type CalloutVariant = "info" | "consent";

export function Callout({
  variant = "info",
  icon,
  children,
}: {
  variant?: CalloutVariant;
  icon?: ReactNode;
  children: ReactNode;
}) {
  const isInfo = variant === "info";
  return (
    <div
      className={cn(
        "callout-text flex items-start gap-2.5 rounded-lg p-3.5",
        isInfo
          ? "border border-border-info bg-tint-blue-soft text-ink-strong-blue"
          : "bg-warning-tint text-warning-ink",
      )}
    >
      <span className={cn("mt-px shrink-0", isInfo ? "text-brand-blue" : "text-warning-ink")}>
        {icon ?? (isInfo ? <InfoIcon size={18} /> : <ShieldIcon size={18} />)}
      </span>
      <div>{children}</div>
    </div>
  );
}
