"use client";
// The Wi web app's frame: a menu on the left on a computer; on a phone a top
// bar whose button opens the same menu over the page.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import {
  CloseIcon,
  HamburgerIcon,
  Logo,
  LogOutIcon,
  MessageCircleIcon,
  PlugIcon,
  SettingsIcon,
  SmartphoneIcon,
  UsersIcon,
  cn,
} from "@/components/ui";
import { appPath } from "@/lib/api/client";
import { getMe, signOut, type WiMe } from "@/lib/api/wi";
import { useWaiting, WaitingProvider } from "./WaitingContext";

const NAV = [
  { href: "/wi", label: "Chat", Icon: MessageCircleIcon },
  { href: "/wi/circle", label: "Circle Intelligence", Icon: UsersIcon },
  { href: "/wi/connectors", label: "Connectors", Icon: PlugIcon },
  { href: "/wi/channels", label: "Channels", Icon: SmartphoneIcon },
  { href: "/wi/settings", label: "Settings", Icon: SettingsIcon },
] as const;

function isActive(pathname: string, href: string): boolean {
  const here = pathname.replace(/\/$/, "");
  const target = appPath(href);
  return href === "/wi" ? here === target : here.startsWith(target);
}

function initialsOf(name: string | null | undefined): string {
  const parts = (name ?? "").trim().split(/\s+/).filter(Boolean);
  return (parts.length ? parts.slice(0, 2).map((p) => p[0]) : ["W"]).join("").toUpperCase();
}

function Menu({ me, onNavigate }: { me: WiMe | null; onNavigate?: () => void }) {
  const pathname = usePathname();
  const { items } = useWaiting();
  return (
    <nav aria-label="Main" className="flex h-full flex-col gap-5 px-4 py-5">
      <div className="flex items-center gap-2.5 px-1">
        <Logo size={30} alt="" />
        <span className="font-display text-xl font-bold text-ink">Wi</span>
      </div>
      <ul className="flex flex-col gap-0.5">
        {NAV.map(({ href, label, Icon }) => {
          const active = isActive(pathname, href);
          return (
            <li key={href}>
              <Link
                href={href}
                onClick={onNavigate}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex min-h-touch items-center gap-3 rounded-md px-3 text-[15px] no-underline",
                  active ? "bg-tint-selected font-semibold text-ink" : "font-medium text-text-secondary hover:bg-surface-page hover:text-ink",
                )}
              >
                <Icon />
                <span className="flex-1">{label}</span>
                {href === "/wi" && items.length > 0 && (
                  <span
                    className="flex h-[22px] min-w-[22px] items-center justify-center rounded-pill bg-brand-blue px-1.5 text-xs font-bold text-white"
                    aria-label={`${items.length} waiting on you`}
                  >
                    {items.length}
                  </span>
                )}
              </Link>
            </li>
          );
        })}
      </ul>
      <div className="flex-1" />
      <div className="flex items-center gap-2.5 rounded-md border border-border-subtle p-2.5">
        <span className="flex size-9 items-center justify-center rounded-pill bg-tint-blue text-sm font-bold text-text-chip">
          {initialsOf(me?.name)}
        </span>
        <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink">{me?.name || "You"}</span>
        <button
          type="button"
          aria-label="Sign out"
          onClick={async () => {
            await signOut();
            // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a wi_web_service page, not part of this app
            window.location.href = "/login"; // the main site's login, outside this app
          }}
          className="flex size-9 items-center justify-center rounded-md text-text-secondary hover:bg-surface-page hover:text-ink"
        >
          <LogOutIcon size={18} />
        </button>
      </div>
    </nav>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<WiMe | null>(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    getMe().then(setMe, () => {});   // a 401 sends the browser to /login (lib/api/client.ts)
  }, []);

  return (
    <div className="flex min-h-dvh w-full bg-surface-page text-ink">
      <aside className="sticky top-0 hidden h-dvh w-[264px] shrink-0 border-r border-border-subtle bg-surface-card lg:block">
        <Menu me={me} />
      </aside>

      {open && (
        <div className="fixed inset-0 z-40 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <div className="relative w-[300px] max-w-[85vw] bg-surface-card shadow-card">
            <button
              type="button"
              aria-label="Close menu"
              onClick={() => setOpen(false)}
              className="absolute right-3 top-4 flex size-11 items-center justify-center text-ink"
            >
              <CloseIcon />
            </button>
            <Menu me={me} onNavigate={() => setOpen(false)} />
          </div>
          <button type="button" aria-label="Close menu" className="flex-1 bg-scrim" onClick={() => setOpen(false)} />
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-border-subtle bg-surface-card px-2 lg:hidden">
          <button
            type="button"
            aria-label="Open menu"
            onClick={() => setOpen(true)}
            className="flex size-11 items-center justify-center text-ink"
          >
            <HamburgerIcon size={22} />
          </button>
          <Logo size={26} alt="" />
          <span className="font-display text-[17px] font-bold">Wi</span>
        </header>
        {children}
      </div>
    </div>
  );
}

export function WiShell({ children }: { children: ReactNode }) {
  return (
    <WaitingProvider>
      <Frame>{children}</Frame>
    </WaitingProvider>
  );
}
