// design-system/components/TabBar/README.md
// The footer navigation: Chats | Twin | Profile | Settings (expert) or
// Chats | Profile (user). Never shown inside a chat, the expert profile or login.
import Link from "next/link";
import type { ReactNode } from "react";
import { cn } from "./cn";

export type TabItem = {
  id: string;
  label: string;
  icon: ReactNode;
  href: string;
  /** Optional count on the icon (the Twin tab: things to teach). 0 or omitted: no badge. */
  badge?: number;
  /** What the count means, for the accessible name: "3 to teach" turns into "Twin, 3 to teach". */
  badgeLabel?: string;
  /** Not open yet (owner, 2026-12-18: Twin, "Coming soon"): shown, not a link. */
  soon?: boolean;
};

export function TabBar({ items, activeId, label = "Main" }: { items: TabItem[]; activeId: string; label?: string }) {
  return (
    <nav aria-label={label} className="border-t border-border-subtle bg-surface-card pb-safe shadow-footer">
      <ul className="m-0 flex list-none p-0">
        {items.map((item) => {
          const active = item.id === activeId;
          const badge = item.badge && item.badge > 0 ? item.badge : undefined;
          if (item.soon) {
            return (
              <li key={item.id} className="flex-1">
                <span aria-disabled="true" aria-label={`${item.label}, coming soon`}
                      className="flex min-h-touch flex-col items-center justify-center gap-0.5 px-2 py-2 text-text-muted">
                  <span className="inline-flex opacity-60">{item.icon}</span>
                  <span className="caption">{item.label} · Soon</span>
                </span>
              </li>
            );
          }
          return (
            <li key={item.id} className="flex-1">
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                aria-label={badge ? `${item.label}, ${item.badgeLabel ?? badge}` : undefined}
                className={cn(
                  "flex min-h-touch flex-col items-center justify-center gap-0.5 px-2 py-2 no-underline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-blue",
                  active ? "text-brand-blue hover:text-brand-blue" : "text-text-secondary hover:text-ink",
                )}
              >
                <span className="relative inline-flex">
                  {item.icon}
                  {badge && (
                    <span
                      aria-hidden="true"
                      className="tag absolute -top-1 -right-3 inline-flex h-4 min-w-4 items-center justify-center rounded-pill bg-brand-blue px-1 text-white"
                    >
                      {badge}
                    </span>
                  )}
                </span>
                <span className={cn("caption", active && "font-semibold")}>{item.label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
