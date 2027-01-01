"use client";
// Settings inside the app's shell, like Connectors and Channels (owner, 2027-01-02: "left bar
// top bar should not change"). The menu and top bar stay; a Profile | Usage & credits tab row
// sits at the top of the content (app/settings/layout.tsx), and only the page under it swaps.
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { UserIcon, WalletIcon, cn } from "@/components/ui";

export const SETTINGS_PAGES = [
  { href: "/settings", label: "Profile", Icon: UserIcon },
  { href: "/settings/usage", label: "Usage & credits", Icon: WalletIcon },
] as const;

export function SettingsFrame({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const here = pathname.replace(/\/$/, "") || "/";
  return (
    <div className="flex w-full max-w-[720px] flex-col gap-6 px-4 py-6 sm:px-8 sm:py-7">
      <nav aria-label="Settings" className="border-b border-border-subtle">
        <ul className="m-0 -mb-px flex list-none gap-1 overflow-x-auto p-0">
          {SETTINGS_PAGES.map(({ href, label, Icon }) => {
            const active = here === href;
            return (
              <li key={href} className="shrink-0">
                <Link
                  href={href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "flex h-10 items-center gap-2 border-b-2 px-3 text-sm no-underline",
                    active ? "border-brand-blue font-medium text-ink" : "border-transparent text-text-secondary hover:text-ink",
                  )}
                >
                  <Icon size={16} />
                  {label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      {children}
    </div>
  );
}

/** A settings page's title and one line under it. */
export function SettingsHeader({ title, subtitle }: { title: string; subtitle: string }) {
  return (
    <header className="flex flex-col gap-1">
      <h2 className="m-0 text-lg font-semibold leading-7 text-ink">{title}</h2>
      <p className="m-0 text-[13px] leading-[18px] text-text-secondary">{subtitle}</p>
    </header>
  );
}
