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

// Looks: design-system/components.css. One filled button per view.
const buttonBase = "wi-btn whitespace-nowrap";
export const buttonPrimary = `${buttonBase} wi-btn--primary`;
export const buttonSecondary = `${buttonBase} wi-btn--secondary`;
export const buttonGhost = `${buttonBase} wi-btn--ghost`;
export const buttonDanger = `${buttonBase} wi-btn--danger-quiet`;
