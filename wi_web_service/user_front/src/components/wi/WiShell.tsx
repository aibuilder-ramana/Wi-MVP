"use client";
// The Wi web app's frame: a menu on the left on a computer (collapsible to a
// rail of icons, remembered in this browser); on a phone a top bar whose
// button opens the same menu over the page.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import {
  CloseIcon,
  HamburgerIcon,
  Wordmark,
  LogInIcon,
  LogOutIcon,
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  PlusIcon,
  SearchIcon,
  PlugIcon,
  SettingsIcon,
  SmartphoneIcon,
  UsersIcon,
  cn,
} from "@/components/ui";
import { GOOGLE_SIGN_IN, signOut, type ChatMe } from "@/lib/api/wi";
import { EXPERT_CHATS_CHANGED, expertChatHref, getExpertChats, type ExpertChatSummary } from "@/lib/api/experts";
import { ChatterProvider, isMember, useChatter } from "./ChatterContext";
import { TitleContext, type ShellTitle } from "./ShellTitle";
import { useWaiting, WaitingProvider } from "./WaitingContext";

// The rest of the app, at the bottom of the menu (they need an account).
const NAV = [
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

const TITLES: Record<string, string> = {
  "/": "Chat with Wi",
  "/circle": "Circle Intelligence",
  "/connectors": "Connectors",
  "/channels": "Channels",
  "/settings": "Settings",
};

function titleOf(pathname: string): string {
  return TITLES[pathname.replace(/\/$/, "") || "/"] ?? "";
}

const EXPERT_CHATS_POLL_MS = 30_000;

/** The user's chats with experts: empty until Wi recommends one; read again
 * when a recommendation opens a chat, on navigation and every half minute. */
function useExpertChats(enabled: boolean): ExpertChatSummary[] {
  const pathname = usePathname();
  const [chats, setChats] = useState<ExpertChatSummary[]>([]);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    const read = () => void getExpertChats().then((list) => live && setChats(list), () => {});
    const first = window.setTimeout(read, 0);
    const timer = window.setInterval(() => document.visibilityState === "visible" && read(), EXPERT_CHATS_POLL_MS);
    window.addEventListener(EXPERT_CHATS_CHANGED, read);
    return () => {
      live = false;
      window.clearTimeout(first);
      window.clearInterval(timer);
      window.removeEventListener(EXPERT_CHATS_CHANGED, read);
    };
  }, [enabled, pathname]);
  return chats;
}

function useExpertParam(): string {
  const pathname = usePathname();
  const [id, setId] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setId(new URLSearchParams(window.location.search).get("chat") ?? ""), 0);
    return () => window.clearTimeout(timer);
  }, [pathname]);
  return id;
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
  "flex size-8 shrink-0 items-center justify-center rounded-md text-text-secondary hover:bg-surface-sunk hover:text-ink";

function NavRow({
  href,
  label,
  Icon,
  collapsed,
  onNavigate,
  badge,
}: {
  href: string;
  label: string;
  Icon: (props: { size?: number }) => ReactNode;
  collapsed: boolean;
  onNavigate?: () => void;
  badge?: number;
}) {
  const pathname = usePathname();
  const active = isActive(pathname, href);
  return (
    <li>
      <Link
        href={href}
        onClick={onNavigate}
        aria-current={active ? "page" : undefined}
        aria-label={collapsed ? label : undefined}
        title={collapsed ? label : undefined}
        className={cn(
          "relative flex items-center rounded-md text-sm no-underline",
          collapsed ? "size-9 justify-center" : "h-10 gap-2.5 px-2 lg:h-8",
          active ? "bg-tint-selected font-medium text-ink" : "text-text-secondary hover:bg-surface-sunk hover:text-ink",
        )}
      >
        <Icon size={16} />
        {!collapsed && <span className="min-w-0 flex-1 truncate">{label}</span>}
        {!!badge && collapsed && (
          <span className="absolute right-1.5 top-1.5 size-2 rounded-pill bg-brand-blue" aria-label={`${badge} waiting on you`} />
        )}
      </Link>
    </li>
  );
}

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
  const { items } = useWaiting();
  const member = isMember(me);
  const experts = useExpertChats(member);
  const pathname = usePathname();
  const search = useExpertParam();
  // The menu's Search: filters what the menu lists.
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const shownItems = q ? items.filter((i) => i.title.toLowerCase().includes(q)) : items;
  const shownExperts = q
    ? experts.filter((e) => `${e.title} ${e.subtitle ?? ""}`.toLowerCase().includes(q))
    : experts;
  return (
    <nav aria-label="Main" className={cn("flex h-full flex-col gap-5 py-3", collapsed ? "items-center px-2" : "px-3")}>
      {collapsed ? (
        <button type="button" aria-label="Expand menu" title="Expand menu" onClick={onToggle} className={toggleClass}>
          <PanelLeftOpenIcon size={16} />
        </button>
      ) : (
        <div className="flex h-8 items-center gap-0.5 pl-2">
          <Link href="/" onClick={onNavigate} aria-label="Wi home" className="no-underline">
            <Wordmark />
          </Link>
          <span className="flex-1" />
          {onToggle && (
            <button type="button" aria-label="Collapse menu" title="Collapse menu" onClick={onToggle} className={toggleClass}>
              <PanelLeftCloseIcon size={16} />
            </button>
          )}
        </div>
      )}

      {collapsed ? (
        <Link
          href="/"
          onClick={onNavigate}
          aria-label="New problem"
          title="New problem"
          className="relative flex size-9 items-center justify-center rounded-md border border-border-control bg-surface-card text-ink no-underline hover:bg-surface-subtle"
        >
          <PlusIcon size={16} />
          {member && items.length > 0 && (
            <span className="absolute -right-0.5 -top-0.5 size-2 rounded-pill bg-brand-blue" aria-label={`${items.length} waiting on you`} />
          )}
        </Link>
      ) : (
        <div className="-mt-2.5 flex flex-col gap-2.5">
          <Link
            href="/"
            onClick={onNavigate}
            aria-current={pathname === "/" ? "page" : undefined}
            className="flex h-10 items-center gap-2 rounded-md border border-border-control bg-surface-card px-3 text-sm font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink lg:h-9"
          >
            <PlusIcon size={15} /> New problem
          </Link>
          {member && (
            <label className="flex h-9 items-center gap-2 rounded-md px-2 text-text-muted lg:h-8">
              <SearchIcon size={15} />
              <span className="sr-only">Search</span>
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search"
                className="min-w-0 flex-1 border-0 bg-transparent text-sm text-ink outline-none placeholder:text-text-muted"
              />
            </label>
          )}
        </div>
      )}

      {member && !collapsed && shownItems.length > 0 && (
        <section aria-label="Waiting on you" className="flex flex-col gap-px">
          <h2 className="m-0 px-2 pb-1.5 text-xs font-medium text-text-muted">Waiting on you</h2>
          <ul className="m-0 flex list-none flex-col gap-px p-0">
            {shownItems.slice(0, 6).map((item) => (
              <li key={item.ref}>
                <Link
                  href="/"
                  onClick={onNavigate}
                  className="flex h-10 items-center gap-2.5 rounded-md px-2 text-sm text-text-secondary no-underline hover:bg-surface-sunk hover:text-ink lg:h-8"
                >
                  <span className="g g-wait" aria-hidden="true" />
                  <span className="min-w-0 flex-1 truncate">{item.title}</span>
                </Link>
              </li>
            ))}
          </ul>
          {shownItems.length > 6 && <p className="caption m-0 px-2 text-text-muted">+{shownItems.length - 6} more in the chat</p>}
        </section>
      )}

      {member && !collapsed && !query && (
        // Problems: each thing the user brings to Wi, with its status. Filled once Wi files problems.
        <section aria-label="Problems" className="flex flex-col gap-px">
          <h2 className="m-0 px-2 pb-1.5 text-xs font-medium text-text-muted">Problems</h2>
          <p className="m-0 px-2 py-0.5 text-[13px] leading-[18px] text-text-muted">Nothing yet. Explain a problem and Wi gets to work.</p>
        </section>
      )}

      {member && !collapsed && shownExperts.length > 0 && (
        <section aria-label="Experts" className="flex flex-col gap-px">
          <h2 className="m-0 px-2 pb-1.5 text-xs font-medium text-text-muted">Experts</h2>
          <ul className="m-0 flex list-none flex-col gap-px p-0">
            {shownExperts.map((e) => {
              const active = pathname.startsWith("/expert-chat") && search === e.id;
              return (
                <li key={e.id}>
                  <Link
                    href={expertChatHref(e.id)}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "flex h-10 items-center gap-2.5 rounded-md px-2 text-sm no-underline lg:h-8",
                      active ? "bg-tint-selected font-medium text-ink" : "text-text-secondary hover:bg-surface-sunk hover:text-ink",
                    )}
                  >
                    <span className="flex size-5 shrink-0 items-center justify-center rounded-pill bg-surface-sunk text-[9.5px] font-semibold text-text-secondary">
                      {e.avatar.initials}
                    </span>
                    <span className="min-w-0 flex-1 truncate">{e.title}</span>
                    {e.unread > 0 && (
                      <span className="text-xs text-text-muted" aria-label={`${e.unread} new`}>
                        {e.unread}
                      </span>
                    )}
                  </Link>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <div className="flex-1" />

      {member && (
        <ul className={cn("m-0 flex list-none flex-col gap-px p-0", collapsed && "items-center")}>
          {NAV.map((item) => (
            <NavRow key={item.href} {...item} collapsed={collapsed} onNavigate={onNavigate} />
          ))}
        </ul>
      )}

      {me && !member ? (
        <SignInBox collapsed={collapsed} freeLeft={me.free_left} />
      ) : (
        <div
          className={cn(
            "flex items-center gap-2.5 rounded-md",
            collapsed ? "flex-col" : "h-11 border border-border-subtle bg-surface-card pl-2 pr-0.5",
          )}
        >
          <span
            title={collapsed ? me?.name || "You" : undefined}
            className="flex size-6 shrink-0 items-center justify-center rounded-pill bg-surface-sunk text-[10.5px] font-semibold text-text-secondary"
          >
            {initialsOf(me?.name)}
          </span>
          {!collapsed && <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink">{me?.name || "You"}</span>}
          <button
            type="button"
            aria-label="Sign out"
            title="Sign out"
            onClick={async () => {
              await signOut();
              // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a wi_web_service page, not part of this app
              window.location.href = "/login"; // the main site's login, outside this app
            }}
            className="flex size-9 items-center justify-center rounded-md text-text-secondary hover:bg-surface-sunk hover:text-ink"
          >
            <LogOutIcon size={15} />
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
         className="flex size-10 items-center justify-center rounded-md bg-brand-blue text-white no-underline hover:bg-brand-blue-hover hover:text-white">
        <LogInIcon size={16} />
      </a>
    );
  }
  return (
    <div className="flex flex-col gap-2.5 rounded-xl border border-border-subtle bg-surface-card p-3">
      <p className="caption m-0 text-text-secondary">
        {freeLeft ? `${freeLeft} free ${freeLeft === 1 ? "message" : "messages"} left. ` : ""}
        Sign in to save your chat, connect Gmail and Calendar, get reminders and connect with experts.
      </p>
      <a href={GOOGLE_SIGN_IN}
         className="inline-flex h-9 items-center justify-center gap-2 rounded-md bg-brand-blue px-4 text-sm font-medium text-white no-underline hover:bg-brand-blue-hover hover:text-white">
        Sign in with Google
      </a>
    </div>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const { me } = useChatter();
  const pathname = usePathname();
  const [custom, setCustom] = useState<ShellTitle | null>(null);
  const [open, setOpen] = useState(false);
  // The static page is built expanded (server snapshot); the browser's choice applies on hydration.
  const collapsed = useSyncExternalStore(subscribeCollapsed, collapsedSnapshot, () => false);

  const toggle = () => setCollapsedEverywhere(!collapsed);

  return (
    <div className="flex min-h-dvh w-full bg-surface-card text-ink">
      <aside
        className={cn(
          "sticky top-0 hidden h-dvh shrink-0 border-r border-border-subtle bg-surface-side transition-[width] duration-150 lg:block",
          collapsed ? "w-[60px]" : "w-[260px]",
        )}
      >
        <Menu me={me} collapsed={collapsed} onToggle={toggle} />
      </aside>

      {open && (
        <div className="fixed inset-0 z-40 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Menu">
          <div className="relative w-[300px] max-w-[85vw] bg-surface-side shadow-card">
            <button
              type="button"
              aria-label="Close menu"
              onClick={() => setOpen(false)}
              className="absolute right-2 top-1.5 flex size-11 items-center justify-center text-ink"
            >
              <CloseIcon />
            </button>
            <Menu me={me} onNavigate={() => setOpen(false)} />
          </div>
          <button type="button" aria-label="Close menu" className="flex-1 bg-scrim" onClick={() => setOpen(false)} />
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-[52px] shrink-0 items-center gap-2 border-b border-border-subtle bg-surface-card px-1.5 lg:px-5">
          <button
            type="button"
            aria-label="Open menu"
            onClick={() => setOpen(true)}
            className="flex size-10 items-center justify-center text-ink lg:hidden"
          >
            <HamburgerIcon size={20} />
          </button>
          {custom ? (
            <div className="flex min-w-0 flex-1 items-center gap-2.5">
              {custom.initials && (
                <span className="flex size-[26px] shrink-0 items-center justify-center rounded-pill bg-surface-sunk text-[11px] font-semibold text-text-secondary">
                  {custom.initials}
                </span>
              )}
              <h1 className="m-0 min-w-0 truncate text-base font-semibold leading-6 text-ink">{custom.title}</h1>
              {custom.subtitle && <span className="hidden truncate text-[13px] text-text-muted sm:inline">{custom.subtitle}</span>}
              {custom.pill && (
                <span className="tag inline-flex h-[22px] shrink-0 items-center rounded-pill bg-surface-subtle px-2 text-text-secondary">{custom.pill}</span>
              )}
            </div>
          ) : (
            <h1 className="m-0 min-w-0 flex-1 truncate text-base font-semibold leading-6 text-ink">{titleOf(pathname)}</h1>
          )}
          {me && !isMember(me) && (
            <div className="flex items-center gap-1 pr-1.5 lg:pr-0">
              <a href={GOOGLE_SIGN_IN} className="hidden h-9 items-center rounded-md px-3 text-sm font-medium text-text-secondary no-underline hover:bg-surface-subtle hover:text-ink sm:inline-flex">
                Sign in
              </a>
              <a href={GOOGLE_SIGN_IN} className="inline-flex h-9 items-center rounded-pill bg-brand-blue px-4 text-sm font-medium text-white no-underline hover:bg-brand-blue-hover hover:text-white">
                Get started
              </a>
            </div>
          )}
        </header>
        <TitleContext.Provider value={setCustom}>{children}</TitleContext.Provider>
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
