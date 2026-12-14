// Small building blocks of the Wi web app's pages (connectors, channels, settings).
import type { ReactNode } from "react";
import { cn } from "@/components/ui";

/** A page's content under the title bar (WiShell): a left-aligned 680px column, as in the design. */
export function WiPage({ intro, children }: { intro?: string; children: ReactNode }) {
  return (
    <div className="flex w-full max-w-[680px] flex-col gap-6 px-4 py-6 sm:px-8 sm:py-7">
      {intro && <p className="m-0 text-[13px] leading-[18px] text-text-secondary">{intro}</p>}
      {children}
    </div>
  );
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return <h2 className="m-0 text-base font-semibold leading-6 text-ink">{children}</h2>;
}

// `highlight` is kept for callers; the design keeps every card neutral and lets the status pill speak.
export function Card({ children, className }: { children: ReactNode; className?: string; highlight?: boolean }) {
  return <div className={cn("flex flex-col gap-2.5 rounded-xl border border-border-subtle bg-surface-card p-4", className)}>{children}</div>;
}

export function IconBox({ children }: { children: ReactNode }) {
  return (
    <span className="flex size-7 shrink-0 items-center justify-center rounded-[7px] bg-surface-sunk text-text-secondary">{children}</span>
  );
}

/** A settings row: label | value | action, on a hairline. */
export function Row({ label, children, action }: { label: ReactNode; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex min-h-14 flex-wrap items-center gap-x-4 gap-y-1.5 border-b border-border-subtle py-2.5">
      <span className="w-[150px] shrink-0 text-[13px] leading-[18px] text-text-secondary">{label}</span>
      <span className="flex min-w-0 flex-1 flex-col text-[13px] leading-[18px] text-ink">{children}</span>
      {action}
    </div>
  );
}

type Status = "connected" | "active" | "soon" | "off";

export function StatusPill({ status }: { status: Status }) {
  if (status === "connected" || status === "active") {
    return (
      <span className="tag inline-flex h-[22px] items-center gap-1.5 rounded-pill bg-success-tint px-2 text-success">
        <span className="size-1.5 rounded-pill bg-success" aria-hidden="true" />
        {status === "connected" ? "Connected" : "Active"}
      </span>
    );
  }
  return (
    <span className="tag inline-flex h-[22px] items-center rounded-pill bg-surface-subtle px-2 text-text-secondary">{status === "soon" ? "Coming soon" : "Off"}</span>
  );
}

// 36px on a computer, 44px on a phone (touch); one filled blue button per view.
const buttonBase =
  "inline-flex h-11 items-center justify-center gap-1.5 whitespace-nowrap rounded-md px-3.5 text-sm font-medium no-underline sm:h-9 disabled:cursor-default";
export const buttonPrimary = `${buttonBase} border border-brand-blue bg-brand-blue text-white hover:border-brand-blue-hover hover:bg-brand-blue-hover hover:text-white disabled:border-disabled-fill disabled:bg-disabled-fill disabled:text-disabled-ink`;
export const buttonSecondary = `${buttonBase} border border-border-control bg-surface-card text-ink hover:bg-surface-subtle hover:text-ink disabled:opacity-60`;
export const buttonGhost = `${buttonBase} border border-transparent bg-transparent text-text-secondary hover:bg-surface-subtle hover:text-ink`;
export const buttonDanger = `${buttonBase} border border-border-control bg-surface-card text-danger-text hover:bg-surface-subtle hover:text-danger-text disabled:opacity-60`;
