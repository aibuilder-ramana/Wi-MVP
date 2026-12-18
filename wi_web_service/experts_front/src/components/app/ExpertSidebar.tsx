"use client";
// The expert app's desktop menu (owner, 2026-12-17: a desktop view like the user
// app's). On a wide screen it replaces the bottom tab bar (ui/Screen.tsx): the Wi
// mark and "Expert", the same tabs (tabsFor), then the User | Expert switch and
// the account. On a phone the tab bar stays and this is not shown.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { Logo, SettingsIcon, cn } from "@/components/ui";
import { useSession } from "@/lib/chats/session";
import { useExpert } from "@/lib/expert/store";
import { tabsFor } from "./AppTabBar";
import { AccountChip, type AccountPerson } from "./Account";

/** The account as the user app shows it (/api/chat/me: name, Google photo, avatar colour), so both
 *  apps show the same person; null until read. */
function useAccount(): AccountPerson | null {
  const [account, setAccount] = useState<AccountPerson | null>(null);
  useEffect(() => {
    let live = true;
    fetch("/api/chat/me", { credentials: "same-origin" })
      .then((r) => (r.ok ? (r.json() as Promise<AccountPerson>) : null))
      .then((me) => { if (live && me) setAccount(me); }, () => {});
    return () => { live = false; };
  }, []);
  return account;
}

async function signOut() {
  await fetch("/auth/logout", { method: "POST", credentials: "same-origin" }).catch(() => {});
  window.location.replace("/");     // the user app, signed out
}

export function ExpertSidebar() {
  const pathname = usePathname() ?? "";
  const session = useSession();
  const features = useExpert().expert?.features;
  const items = session.status === "ready"
    ? tabsFor(session, { toTeach: session.me.twin?.to_teach ?? 0 }, features)
    : [];
  const user = session.status === "ready" ? session.me.user : null;
  const isExpert = session.status === "ready" && session.isExpert;
  const account = useAccount();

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
          if (item.soon) {
            return (
              <li key={item.id}>
                <span aria-disabled="true" className="flex h-10 items-center gap-2.5 rounded-lg px-2.5 text-[14px] text-text-muted">
                  <span className="flex size-[18px] items-center justify-center opacity-60 [&_svg]:size-[18px]">{item.icon}</span>
                  <span className="flex-1">{item.label}</span>
                  <span className="rounded-pill bg-surface-card px-2 py-0.5 text-[11px] font-medium text-text-secondary ring-1 ring-border-subtle">Coming soon</span>
                </span>
              </li>
            );
          }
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

      {/* Settings (with Terms and privacy) when it isn't one of the tabs: above the account. */}
      {isExpert && !items.some((item) => item.id === "settings") && (
        <Link href="/settings" aria-current={pathname === "/settings" ? "page" : undefined}
              className={cn("-mb-4 flex h-10 items-center gap-2.5 rounded-lg px-2.5 text-[14px] no-underline transition-colors",
                            pathname === "/settings" ? "bg-surface-card font-medium text-ink shadow-sm ring-1 ring-border-subtle"
                              : "text-text-secondary hover:bg-surface-card/70 hover:text-ink")}>
          <span className="flex size-[18px] items-center justify-center [&_svg]:size-[18px]"><SettingsIcon /></span>
          Settings
        </Link>
      )}

      {/* The bottom of the menu, the same as the user app's (Account.tsx): the account. User | Expert
          is at the top right (owner, 2026-12-18), not here. */}
      {user && <AccountChip person={account ?? { name: user.name }} onSignOut={() => void signOut()} />}
    </nav>
  );
}
