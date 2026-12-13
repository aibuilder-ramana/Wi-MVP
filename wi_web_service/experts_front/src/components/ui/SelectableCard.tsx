// design-system/components/SelectableCard/README.md
// A whole card that is one tap target: profile matches, services, accounts.
import type { ReactNode } from "react";
import { CheckIcon } from "./icons";
import { cn } from "./cn";

type CardState = "default" | "selected" | "connected";

export function SelectableCard({
  title,
  detail,
  leading,
  state = "default",
  onClick,
}: {
  title: string;
  detail?: string;
  /** Avatar or a 40–44px icon tile. */
  leading?: ReactNode;
  state?: CardState;
  onClick?: () => void;
}) {
  // Without onClick it's a read-only card (e.g. "Google connected"): render a
  // div, not a button that does nothing.
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      {...(onClick ? { type: "button" as const, onClick, "aria-pressed": state === "selected" } : {})}
      className={cn(
        "flex w-full items-center gap-3 rounded-xl p-3.5 text-left",
        state === "default" && "border border-border-subtle bg-surface-card",
        state === "selected" && "border-emphasis border-brand-blue bg-tint-selected",
        state === "connected" && "border border-success-border bg-success-tint",
      )}
    >
      {leading && <span className="shrink-0">{leading}</span>}
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="label truncate text-ink">{title}</span>
        {detail && (
          <span
            className={cn(
              "caption truncate",
              state === "connected" ? "text-success-ink" : "text-text-secondary",
            )}
          >
            {detail}
          </span>
        )}
      </span>
      {state !== "default" && (
        <span
          className={cn(
            "inline-flex size-6 shrink-0 items-center justify-center rounded-full text-white animate-[wiShow_0.3s_ease-out]",
            state === "selected" ? "bg-brand-blue" : "bg-success",
          )}
        >
          <CheckIcon size={14} strokeWidth={3} />
        </span>
      )}
    </Tag>
  );
}

/** 40–44px icon tile: tint-blue square with a brand-blue icon. */
export function IconTile({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex size-11 items-center justify-center rounded-md bg-tint-blue text-brand-blue">
      {children}
    </span>
  );
}
