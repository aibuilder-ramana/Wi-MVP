// Small building blocks of the Wi web app's pages (connectors, channels, settings).
import type { ReactNode } from "react";
import { CheckIcon, cn } from "@/components/ui";

export function WiPage({ title, intro, children }: { title: string; intro?: string; children: ReactNode }) {
  return (
    <div className="mx-auto flex w-full max-w-[880px] flex-col gap-7 px-4 py-8 sm:px-8 sm:py-10">
      <div className="flex flex-col gap-2">
        <h1 className="h1 m-0">{title}</h1>
        {intro && <p className="body-lg m-0 text-text-secondary">{intro}</p>}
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
        "flex flex-col gap-3 rounded-xl border bg-surface-card p-4 sm:p-5",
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
    <span className="flex size-11 shrink-0 items-center justify-center rounded-md bg-tint-blue text-brand-blue">{children}</span>
  );
}

type Status = "connected" | "active" | "soon" | "off";

export function StatusPill({ status }: { status: Status }) {
  if (status === "connected" || status === "active") {
    return (
      <span className="tag inline-flex items-center gap-1 rounded-pill border border-success-border bg-success-tint px-2.5 py-1 text-success-ink">
        <CheckIcon size={13} strokeWidth={2.5} />
        {status === "connected" ? "Connected" : "Active"}
      </span>
    );
  }
  return (
    <span className="tag rounded-pill bg-disabled-fill px-2.5 py-1 text-disabled-ink">{status === "soon" ? "Coming soon" : "Not connected"}</span>
  );
}

export const buttonPrimary =
  "inline-flex h-10 items-center justify-center rounded-md bg-brand-blue px-4 text-sm font-semibold text-white no-underline hover:text-white disabled:bg-disabled-fill disabled:text-disabled-ink";
export const buttonSecondary =
  "inline-flex h-10 items-center justify-center rounded-md border border-border-control bg-surface-card px-4 text-sm font-semibold text-ink no-underline hover:border-brand-blue hover:text-ink disabled:opacity-60";
export const buttonDanger =
  "inline-flex h-10 items-center justify-center rounded-md border border-danger-text bg-surface-card px-4 text-sm font-semibold text-danger-text no-underline hover:text-danger-text disabled:opacity-60";
