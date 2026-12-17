"use client";
// design-system/README.md › Layout: every web screen has three parts —
// header, scrolling content, sticky footer with the one main button.
//
// A phone: the screen fills the phone, as it always did. A wide screen (lg,
// 1024px+; owner, 2026-12-17: "on desktop it covers the entire page, never a
// phone view") has two frames:
//   app    the expert's menu on the left, the page on the right: every screen
//          of the signed-in app (tabs, Calendar's and Twin's pages, prices).
//   focus  a single task (sign-up steps, login, legal): the page splits, a
//          panel on the left (FocusRail: the Wi mark, the sign-up steps) and
//          the task on the right.
// Screen picks the frame from the page (frameFor); a page can say it.
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { ExpertSidebar } from "@/components/app/ExpertSidebar";
import { FocusRail } from "@/components/app/FocusRail";
import { useLoadedExpert } from "@/lib/expert/store";
import { cn } from "./cn";

type Frame = "app" | "focus";

// Desktop footer: the buttons in a row on the right, the main one last (Linear,
// Stripe); a phone keeps the full-width stack.
const footerRow =
  "flex w-full flex-col gap-1 lg:flex-row-reverse lg:items-center lg:justify-start lg:gap-3 lg:[&>*]:w-auto lg:[&>*]:min-w-[168px]";

export function Screen({
  header,
  footer,
  nav,
  flush = false,
  detail,
  frame,
  wide = false,
  children,
}: {
  header?: ReactNode;
  /** The main button (and at most one quiet link under it). */
  footer?: ReactNode;
  /** The app's bottom navigation (a `TabBar`), below the footer, on a phone only. */
  nav?: ReactNode;
  /** Edge-to-edge content (a list of full-width rows): no padding, no gap. */
  flush?: boolean;
  /** A wide screen only: a pane on the right of the content (the open chat, two-pane chats). */
  detail?: ReactNode;
  /** The wide-screen frame. Omitted: from the page (frameFor). */
  frame?: Frame;
  /** App frame: a dashboard (two columns) gets 1040px; a page of rows or a form, 760px. */
  wide?: boolean;
  children: ReactNode;
}) {
  const pathname = usePathname() ?? "";
  const lifecycle = useLoadedExpert().expert?.lifecycle;
  const chosen: Frame = frame ?? (nav ? "app" : frameFor(pathname, lifecycle));

  if (chosen === "app") {
    // One column for the header, the content and the footer, so their left edges line up.
    const col = wide ? "lg:max-w-[1040px]" : "lg:max-w-[760px]";
    const edge = wide ? "lg:[&>header]:px-[max(2.5rem,calc((100%-1040px)/2+2.5rem))]" : "lg:[&>header]:px-[max(2.5rem,calc((100%-760px)/2+2.5rem))]";
    return (
      <div className="flex h-dvh w-full bg-surface-page text-ink">
        <aside className="hidden w-[248px] shrink-0 border-r border-border-subtle bg-surface-side lg:flex">
          <ExpertSidebar />
        </aside>
        <div className={detail
          ? "flex h-dvh w-full min-w-0 flex-1 flex-col lg:mx-0 lg:w-[380px] lg:max-w-none lg:flex-none lg:border-r lg:border-border-subtle"
          : cn("flex h-dvh w-full min-w-0 flex-1 flex-col lg:max-w-none", edge)}>
          {header}
          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
            <div className={flush ? cn("flex min-h-full flex-col", !detail && cn("sm:mx-auto sm:w-full sm:max-w-[600px]", col))
              : cn("flex min-h-full flex-col gap-5 p-5 sm:mx-auto sm:w-full sm:max-w-[600px] lg:gap-6 lg:px-10 lg:py-8", col)}>
              {children}
            </div>
          </div>
          {footer && (
            <footer className="flex flex-col gap-1 border-t border-border-subtle bg-surface-card px-5 pt-3 pb-4 shadow-footer lg:items-center lg:py-4 lg:shadow-none">
              <div className={cn(footerRow, "sm:mx-auto sm:max-w-[600px]", col, "lg:px-5")}>{footer}</div>
            </footer>
          )}
          {nav && <div className="lg:hidden">{nav}</div>}
        </div>
        {detail && <section className="hidden h-dvh min-w-0 flex-1 lg:flex">{detail}</section>}
      </div>
    );
  }

  return (
    <div className="flex h-dvh w-full bg-surface-page text-ink lg:bg-surface-card">
      <aside className="hidden w-[38%] min-w-[360px] max-w-[500px] shrink-0 border-r border-border-subtle bg-surface-side lg:flex">
        <FocusRail />
      </aside>
      {/* A phone or a tablet: the whole screen. A wide screen: the rest of the page. */}
      <div className="flex h-dvh w-full min-w-0 flex-1 flex-col lg:max-w-none lg:[&>header]:border-transparent lg:[&>header]:px-[max(3rem,calc((100%-600px)/2))] lg:[&>header]:pt-6">
        {header}
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          {/* min-h-full: content marked mt-auto (a TrustNote) sits right above the footer. */}
          <div className={flush ? "flex min-h-full flex-col sm:mx-auto sm:w-full sm:max-w-[600px]"
            : "flex min-h-full flex-col gap-5 p-5 sm:mx-auto sm:w-full sm:max-w-[600px] lg:gap-6 lg:px-0 lg:pt-6 lg:pb-10"}>
            {children}
          </div>
        </div>
        {footer && (
          <footer className="flex flex-col gap-1 border-t border-border-subtle bg-surface-card px-5 pt-3 pb-4 shadow-footer lg:items-center lg:px-12 lg:py-5 lg:shadow-none">
            <div className={cn(footerRow, "sm:mx-auto sm:max-w-[600px]")}>{footer}</div>
          </footer>
        )}
        {nav}
      </div>
    </div>
  );
}

/** The wide-screen frame for a page: sign-up, login and legal are single tasks;
 *  a sign-up page opened again after sign-up (prices, profile) is part of the app. */
export function frameFor(pathname: string, lifecycle?: string): Frame {
  if (pathname === "/" || pathname.startsWith("/login") || pathname.startsWith("/legal")) return "focus";
  if (pathname.startsWith("/onboarding")) return lifecycle && lifecycle !== "onboarding" ? "app" : "focus";
  return "app";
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
