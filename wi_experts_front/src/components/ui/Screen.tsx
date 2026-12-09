// design-system/README.md › Layout: every web screen has three parts —
// header, scrolling content, sticky footer with the one main button.
import type { ReactNode } from "react";

export function Screen({
  header,
  footer,
  nav,
  flush = false,
  children,
}: {
  header?: ReactNode;
  /** The main button (and at most one quiet link under it). */
  footer?: ReactNode;
  /** The app's bottom navigation (a `TabBar`), below the footer. Omit it on chat, profile and login screens. */
  nav?: ReactNode;
  /** Edge-to-edge content (a list of full-width rows): no padding, no gap. */
  flush?: boolean;
  children: ReactNode;
}) {
  return (
    // w-full + max-w: 390px on wide screens, never wider than a narrower phone (375px).
    <div className="flex h-dvh w-full max-w-screen-mobile flex-col bg-surface-page text-ink">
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
