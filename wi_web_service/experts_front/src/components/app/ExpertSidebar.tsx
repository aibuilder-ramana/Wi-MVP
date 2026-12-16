"use client";
// The expert app's desktop menu (owner, 2026-12-17: a desktop view like the user
// app's). On a wide screen it replaces the bottom tab bar (ui/Screen.tsx): the Wi
// mark and "Expert", the same tabs (tabsFor), then the User | Expert switch and
// the account. On a phone the tab bar stays and this is not shown.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Logo, cn } from "@/components/ui";
import { useSession } from "@/lib/chats/session";
import { useExpert } from "@/lib/expert/store";
import { tabsFor } from "./AppTabBar";

export function ExpertSidebar() {
  const pathname = usePathname() ?? "";
  const session = useSession();
  const features = useExpert().expert?.features;
  const items = session.status === "ready"
    ? tabsFor(session, { toTeach: session.me.twin?.to_teach ?? 0 }, features)
    : [];
  const user = session.status === "ready" ? session.me.user : null;
  const isExpert = session.status === "ready" && session.isExpert;

  return (
    <nav aria-label="Main" className="flex h-full w-full flex-col gap-6 px-3 py-4">
      <div className="flex items-center gap-2 px-2">
        <Logo size={22} />
        <span className="text-[15px] font-semibold tracking-[-0.01em] text-ink">Wi</span>
        {isExpert && <span className="rounded-pill bg-surface-card px-2 py-0.5 text-[11.5px] font-medium text-text-secondary ring-1 ring-border-subtle">Expert</span>}
      </div>

      <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
        {items.map((item) => {
          const active = pathname === item.href || pathname.startsWith(`${item.href}/`)
            || (item.href === "/chats" && pathname.startsWith("/chat"));
          return (
            <li key={item.id}>
              <Link href={item.href} aria-current={active ? "page" : undefined}
                    className={cn("flex h-10 items-center gap-2.5 rounded-lg px-2.5 text-[14px] no-underline transition-colors",
                                  active ? "bg-surface-card font-medium text-ink shadow-sm ring-1 ring-border-subtle"
                                    : "text-text-secondary hover:bg-surface-card/70 hover:text-ink")}>
                <span className="flex size-[18px] items-center justify-center [&_svg]:size-[18px]">{item.icon}</span>
                <span className="flex-1">{item.label}</span>
                {!!item.badge && (
                  <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-pill bg-brand-blue px-1.5 text-[11px] font-semibold text-white"
                        aria-label={item.badgeLabel ?? String(item.badge)}>
                    {item.badge}
                  </span>
                )}
              </Link>
            </li>
          );
        })}
      </ul>

      <div className="flex-1" />

      {isExpert && (
        <div role="group" aria-label="Switch view" className="mx-1 grid grid-cols-2 rounded-pill bg-surface-sunk p-0.5 text-center text-[13px] font-medium">
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- the user app at the site root, outside /experts */}
          <a href="/" className="rounded-pill py-1.5 text-text-secondary no-underline hover:text-ink">User</a>
          <span aria-current="page" className="rounded-pill bg-surface-card py-1.5 text-ink shadow-sm">Expert</span>
        </div>
      )}

      {user && (
        <div className="flex items-center gap-2.5 rounded-xl border border-border-subtle bg-surface-card px-2.5 py-2">
          {user.avatar.url ? (
            // eslint-disable-next-line @next/next/no-img-element -- a Google photo URL
            <img src={user.avatar.url} alt="" width={28} height={28} referrerPolicy="no-referrer" className="size-7 rounded-full object-cover" />
          ) : (
            <span className="flex size-7 items-center justify-center rounded-full bg-ink text-[11px] font-semibold text-surface-card">{user.avatar.initials}</span>
          )}
          <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink">{user.name || "You"}</span>
        </div>
      )}
    </nav>
  );
}
