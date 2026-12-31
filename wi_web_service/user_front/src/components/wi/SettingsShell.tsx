"use client";
// Settings as its own screen, like ChatGPT's (owner, 2026-12-31): a settings menu with
// "Back to chat" replaces the app's menu; the page sits in a centred column. On a phone the
// menu is a row of tabs under "Back to chat".
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { ArrowLeftIcon, UserIcon, WalletIcon, cn } from "@/components/ui";

export const SETTINGS_PAGES = [
  { href: "/settings", label: "Profile", Icon: UserIcon },
  { href: "/settings/usage", label: "Usage & credits", Icon: WalletIcon },
] as const;

export function isSettings(pathname: string): boolean {
  const here = pathname.replace(/\/$/, "") || "/";
  return here === "/settings" || here.startsWith("/settings/");
}

export function SettingsFrame({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const here = pathname.replace(/\/$/, "") || "/";
  return (
    <div className="flex min-h-dvh w-full flex-col bg-surface-card text-ink lg:flex-row">
      <aside className="shrink-0 border-b border-border-subtle bg-surface-side lg:sticky lg:top-0 lg:h-dvh lg:w-[260px] lg:border-b-0 lg:border-r">
        <nav aria-label="Settings" className="flex flex-col gap-2 px-3 py-3 lg:gap-5">
          <Link href="/" className="flex h-10 items-center gap-2.5 self-start rounded-md px-2 text-sm text-text-secondary no-underline hover:bg-surface-sunk hover:text-ink lg:h-8 lg:self-stretch">
            <ArrowLeftIcon size={16} />
            Back to chat
          </Link>
          <section className="flex flex-col">
            <h2 className="m-0 hidden px-2 pb-1.5 text-xs font-medium text-text-muted lg:block">Settings</h2>
            <ul className="m-0 flex list-none gap-1 overflow-x-auto p-0 lg:flex-col lg:gap-px">
              {SETTINGS_PAGES.map(({ href, label, Icon }) => {
                const active = here === href;
                return (
                  <li key={href} className="shrink-0">
                    <Link
                      href={href}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "flex h-10 items-center gap-2.5 rounded-md px-3 text-sm no-underline lg:h-8 lg:px-2",
                        active ? "bg-tint-selected font-medium text-ink" : "text-text-secondary hover:bg-surface-sunk hover:text-ink",
                      )}
                    >
                      <Icon size={16} />
                      {label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </section>
        </nav>
      </aside>
      <main className="flex min-w-0 flex-1 justify-center">
        <div className="flex w-full max-w-[720px] flex-col gap-8 px-4 py-7 sm:px-8 lg:py-14">{children}</div>
      </main>
    </div>
  );
}

/** A settings page's title and one line under it. */
export function SettingsHeader({ title, subtitle }: { title: string; subtitle: string }) {
  return (
    <header className="flex flex-col gap-1.5">
      <h1 className="m-0 text-[26px] font-semibold leading-8 tracking-[-0.01em] text-ink">{title}</h1>
      <p className="m-0 text-[15px] leading-[22px] text-text-secondary">{subtitle}</p>
    </header>
  );
}
