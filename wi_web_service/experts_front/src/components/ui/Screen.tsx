// design-system/README.md › Layout: every web screen has three parts —
// header, scrolling content, sticky footer with the one main button.
import type { ReactNode } from "react";
import { ExpertSidebar } from "@/components/app/ExpertSidebar";
import { cn } from "./cn";

export function Screen({
  header,
  footer,
  nav,
  flush = false,
  detail,
  children,
}: {
  header?: ReactNode;
  /** The main button (and at most one quiet link under it). */
  footer?: ReactNode;
  /** The app's bottom navigation (a `TabBar`), below the footer. Omit it on chat, profile and login screens. */
  nav?: ReactNode;
  /** Edge-to-edge content (a list of full-width rows): no padding, no gap. */
  flush?: boolean;
  /** A wide screen only: a pane on the right of the content (the open chat, two-pane chats). */
  detail?: ReactNode;
  children: ReactNode;
}) {
  if (nav) {
    // A tab screen (owner, 2026-12-17: a desktop view like the user app's). Phone:
    // as before, the tab bar at the bottom. Wide screen (lg): the expert menu on
    // the left instead of the tab bar, the content in a roomy centred column.
    return (
      <div className="flex h-dvh w-full bg-surface-page text-ink">
        <aside className="hidden w-[248px] shrink-0 border-r border-border-subtle bg-surface-side lg:flex">
          <ExpertSidebar />
        </aside>
        <div className={detail
          ? "mx-auto flex h-dvh w-full max-w-screen-mobile min-w-0 flex-1 flex-col lg:mx-0 lg:w-[380px] lg:max-w-none lg:flex-none lg:border-r lg:border-border-subtle"
          : "mx-auto flex h-dvh w-full max-w-screen-mobile min-w-0 flex-1 flex-col lg:max-w-none"}>
          {header}
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
            <div className={flush ? cn("flex min-h-full flex-col", !detail && "lg:mx-auto lg:w-full lg:max-w-[880px]")
              : "flex min-h-full flex-col gap-5 p-5 lg:mx-auto lg:w-full lg:max-w-[880px] lg:gap-6 lg:px-10 lg:py-8"}>
              {children}
            </div>
          </div>
          {footer && (
            <footer className="flex flex-col gap-1 border-t border-border-subtle bg-surface-card px-5 pt-3 pb-4 shadow-footer lg:items-center">
              <div className="flex w-full flex-col gap-1 lg:max-w-[880px] lg:px-5">{footer}</div>
            </footer>
          )}
          <div className="lg:hidden">{nav}</div>
        </div>
        {detail && <section className="hidden h-dvh min-w-0 flex-1 lg:flex">{detail}</section>}
      </div>
    );
  }
  return (
    // w-full + max-w: 390px on wide screens, never wider than a narrower phone (375px).
    // A wide screen: a centred card on the page (owner, 2026-12-17), not a full-height strip.
    <div className="flex h-dvh w-full max-w-screen-mobile flex-col bg-surface-page text-ink lg:my-8 lg:h-[calc(100dvh-4rem)] lg:max-w-[480px] lg:overflow-hidden lg:rounded-2xl lg:border lg:border-border-subtle lg:shadow-card">
      {header}
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        {/* min-h-full: content marked mt-auto (a TrustNote) sits right above the footer. */}
        <div className={flush ? "flex min-h-full flex-col" : "flex min-h-full flex-col gap-5 p-5"}>{children}</div>
      </div>
      {footer && (
        <footer className="flex flex-col gap-1 border-t border-border-subtle bg-surface-card px-5 pt-3 pb-4 shadow-footer">
          {footer}
        </footer>
      )}
      {nav}
    </div>
  );
}

/** Screen title (one h1 per screen) + optional intro line. */
export function ScreenTitle({ title, intro }: { title: string; intro?: ReactNode }) {
  return (
    <div className="flex flex-col gap-2 animate-[wiPop_0.4s_ease-out]">
      <h1 className="h1 m-0 text-ink">{title}</h1>
      {intro && <p className="body-lg m-0 text-text-secondary">{intro}</p>}
    </div>
  );
}
