"use client";
// The Wi web app's frame: a menu on the left on a computer (collapsible to a
// rail of icons, remembered in this browser); on a phone a top bar whose
// button opens the same menu over the page.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, useSyncExternalStore, type ReactNode } from "react";
import {
  CloseIcon,
  HamburgerIcon,
  Logo,
  LogInIcon,
  LogOutIcon,
  MessageCircleIcon,
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  PlugIcon,
  SettingsIcon,
  SmartphoneIcon,
  UsersIcon,
  cn,
} from "@/components/ui";
import { GOOGLE_SIGN_IN, signOut, type ChatMe } from "@/lib/api/wi";
import { ChatterProvider, isMember, useChatter } from "./ChatterContext";
import { useWaiting, WaitingProvider } from "./WaitingContext";

const NAV = [
  { href: "/", label: "Chat", Icon: MessageCircleIcon },
  { href: "/circle", label: "Circle Intelligence", Icon: UsersIcon },
  { href: "/connectors", label: "Connectors", Icon: PlugIcon },
  { href: "/channels", label: "Channels", Icon: SmartphoneIcon },
  { href: "/settings", label: "Settings", Icon: SettingsIcon },
] as const;

function isActive(pathname: string, href: string): boolean {
  const here = pathname.replace(/\/$/, "") || "/";
  return href === "/" ? here === "/" : here === href || here.startsWith(`${href}/`);
}

function initialsOf(name: string | null | undefined): string {
  const parts = (name ?? "").trim().split(/\s+/).filter(Boolean);
  return (parts.length ? parts.slice(0, 2).map((p) => p[0]) : ["W"]).join("").toUpperCase();
}

const COLLAPSED_KEY = "wi.menu.collapsed";

function readCollapsed(): boolean {
  try {
    return window.localStorage.getItem(COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

const listeners = new Set<() => void>();
let collapsedNow: boolean | null = null;   // null until first read in the browser

function collapsedSnapshot(): boolean {
  if (collapsedNow === null) collapsedNow = readCollapsed();
  return collapsedNow;
}

function subscribeCollapsed(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function setCollapsedEverywhere(collapsed: boolean): void {
  collapsedNow = collapsed;
  try {
    window.localStorage.setItem(COLLAPSED_KEY, collapsed ? "1" : "0");
  } catch {
    // private window or blocked storage: the choice just isn't remembered
  }
  listeners.forEach((listener) => listener());
}

const toggleClass =
  "flex size-9 shrink-0 items-center justify-center rounded-md text-text-secondary hover:bg-surface-page hover:text-ink";

function Menu({
  me,
  onNavigate,
  collapsed = false,
  onToggle,
}: {
  me: ChatMe | null;
  onNavigate?: () => void;
  collapsed?: boolean;
  onToggle?: () => void;
}) {
  const pathname = usePathname();
  const { items } = useWaiting();
  const member = isMember(me);
  // Before signing in only the chat is there; the other pages need an account.
  const nav = member ? NAV : NAV.filter((item) => item.href === "/");
  return (
    <nav aria-label="Main" className={cn("flex h-full flex-col gap-5 py-5", collapsed ? "items-center px-2" : "px-4")}>
      {collapsed ? (
        <button type="button" aria-label="Expand menu" title="Expand menu" onClick={onToggle} className={toggleClass}>
          <PanelLeftOpenIcon />
        </button>
      ) : (
        <div className="flex items-center gap-2.5 px-1">
          <Logo size={30} alt="" />
          <span className="flex-1 font-display text-xl font-bold text-ink">Wi</span>
          {onToggle && (
            <button type="button" aria-label="Collapse menu" title="Collapse menu" onClick={onToggle} className={toggleClass}>
              <PanelLeftCloseIcon />
            </button>
          )}
        </div>
      )}
      <ul className={cn("flex flex-col gap-0.5", collapsed && "items-center")}>
        {nav.map(({ href, label, Icon }) => {
          const active = isActive(pathname, href);
          return (
            <li key={href}>
              <Link
                href={href}
                onClick={onNavigate}
                aria-current={active ? "page" : undefined}
                aria-label={collapsed ? label : undefined}
                title={collapsed ? label : undefined}
                className={cn(
                  "relative flex min-h-touch items-center rounded-md text-[15px] no-underline",
                  collapsed ? "min-w-touch justify-center" : "gap-3 px-3",
                  active ? "bg-tint-selected font-semibold text-ink" : "font-medium text-text-secondary hover:bg-surface-page hover:text-ink",
                )}
              >
                <Icon />
                {!collapsed && <span className="flex-1">{label}</span>}
                {collapsed && href === "/" && items.length > 0 && (
                  <span
                    className="absolute right-1.5 top-1.5 size-2.5 rounded-pill bg-brand-blue"
                    aria-label={`${items.length} waiting on you`}
                  />
                )}
                {!collapsed && href === "/" && items.length > 0 && (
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
      {me && !member ? (
        <SignInBox collapsed={collapsed} freeLeft={me.free_left} />
      ) : (
        <div className={cn("flex items-center gap-2.5 rounded-md", collapsed ? "flex-col" : "border border-border-subtle p-2.5")}>
          <span
            title={collapsed ? me?.name || "You" : undefined}
            className="flex size-9 items-center justify-center rounded-pill bg-tint-blue text-sm font-bold text-text-chip"
          >
            {initialsOf(me?.name)}
          </span>
          {!collapsed && <span className="min-w-0 flex-1 truncate text-sm font-semibold text-ink">{me?.name || "You"}</span>}
          <button
            type="button"
            aria-label="Sign out"
            title="Sign out"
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
      )}
    </nav>
  );
}

function SignInBox({ collapsed, freeLeft }: { collapsed: boolean; freeLeft: number | null }) {
  if (collapsed) {
    return (
      <a href={GOOGLE_SIGN_IN} aria-label="Sign in with Google" title="Sign in with Google"
         className="flex size-11 items-center justify-center rounded-md bg-brand-blue text-white no-underline">
        <LogInIcon size={18} />
      </a>
    );
  }
  return (
    <div className="flex flex-col gap-2.5 rounded-md border border-border-subtle p-3">
      <p className="caption m-0 text-text-secondary">
        {freeLeft ? `${freeLeft} free ${freeLeft === 1 ? "message" : "messages"} to try Wi. ` : ""}
        Sign in to keep your chat, connect Gmail and Calendar, and get reminders.
      </p>
      <a href={GOOGLE_SIGN_IN}
         className="inline-flex h-10 items-center justify-center gap-2 rounded-md bg-brand-blue px-4 text-sm font-semibold text-white no-underline hover:text-white">
        <LogInIcon size={16} /> Sign in with Google
      </a>
    </div>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const { me } = useChatter();
  const [open, setOpen] = useState(false);
  // The static page is built expanded (server snapshot); the browser's choice applies on hydration.
  const collapsed = useSyncExternalStore(subscribeCollapsed, collapsedSnapshot, () => false);

  const toggle = () => setCollapsedEverywhere(!collapsed);

  return (
    <div className="flex min-h-dvh w-full bg-surface-page text-ink">
      <aside
        className={cn(
          "sticky top-0 hidden h-dvh shrink-0 border-r border-border-subtle bg-surface-card transition-[width] duration-150 lg:block",
          collapsed ? "w-[72px]" : "w-[264px]",
        )}
      >
        <Menu me={me} collapsed={collapsed} onToggle={toggle} />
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
    <ChatterProvider>
      <WaitingProvider>
        <Frame>{children}</Frame>
      </WaitingProvider>
    </ChatterProvider>
  );
}
