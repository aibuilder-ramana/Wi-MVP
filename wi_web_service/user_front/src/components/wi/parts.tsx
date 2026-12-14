// Small building blocks of the Wi web app's pages (connectors, channels, settings).
import type { ReactNode } from "react";
import { CheckIcon, cn } from "@/components/ui";

export function WiPage({ title, intro, children }: { title: string; intro?: string; children: ReactNode }) {
  return (
    <div className="mx-auto flex w-full max-w-[760px] flex-col gap-8 px-4 py-8 sm:px-8 sm:py-10">
      <div className="flex flex-col gap-2">
        <h1 className="h1 m-0">{title}</h1>
        {intro && <p className="body m-0 text-text-secondary">{intro}</p>}
      </div>
      {children}
    </div>
  );
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return <h2 className="type-overline m-0 text-text-muted">{children}</h2>;
}

export function Card({ children, className, highlight }: { children: ReactNode; className?: string; highlight?: boolean }) {
  return (
    <div
      className={cn(
        "flex flex-col gap-3 rounded-xl border bg-surface-card p-4",
        highlight ? "border-success-border" : "border-border-subtle",
        className,
      )}
    >
      {children}
    </div>
  );
}

export function IconBox({ children }: { children: ReactNode }) {
  return (
    <span className="flex size-10 shrink-0 items-center justify-center rounded-md bg-surface-subtle text-text-secondary">{children}</span>
  );
}

type Status = "connected" | "active" | "soon" | "off";

export function StatusPill({ status }: { status: Status }) {
  if (status === "connected" || status === "active") {
    return (
      <span className="tag inline-flex h-[22px] items-center gap-1 rounded-pill bg-success-tint px-2 text-success">
        <CheckIcon size={12} strokeWidth={2.5} />
        {status === "connected" ? "Connected" : "Active"}
      </span>
    );
  }
  return (
    <span className="tag inline-flex h-[22px] items-center rounded-pill bg-surface-subtle px-2 text-text-secondary">{status === "soon" ? "Coming soon" : "Not connected"}</span>
  );
}

// 36px on a computer, 44px on a phone (touch); one filled blue button per view.
const buttonBase =
  "inline-flex h-11 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-3.5 text-sm font-medium no-underline sm:h-9 disabled:cursor-default";
export const buttonPrimary = `${buttonBase} border border-brand-blue bg-brand-blue text-white hover:border-brand-blue-hover hover:bg-brand-blue-hover hover:text-white disabled:border-disabled-fill disabled:bg-disabled-fill disabled:text-disabled-ink`;
export const buttonSecondary = `${buttonBase} border border-border-control bg-surface-card text-ink hover:bg-surface-subtle hover:text-ink disabled:opacity-60`;
export const buttonGhost = `${buttonBase} border border-transparent bg-transparent text-text-secondary hover:bg-surface-subtle hover:text-ink`;
export const buttonDanger = `${buttonBase} border border-border-control bg-surface-card text-danger-text hover:bg-surface-subtle hover:text-danger-text disabled:opacity-60`;
