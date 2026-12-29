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
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  MessageCircleIcon,
  AwardIcon,
  InboxIcon,
  PlugIcon,
  SettingsIcon,
  SmartphoneIcon,
  cn,
} from "@/components/ui";
import { signOut, type ChatMe } from "@/lib/api/wi";
import { SignUpDialog, nextAfterSignUp, openSignUp } from "./WhatsAppSignUp";
import { AccountChip } from "./Account";
import { EXPERT_CHATS_CHANGED, expertChatHref, getExpertChats, type ExpertChatSummary } from "@/lib/api/experts";
import { ChatterProvider, isMember, useChatter } from "./ChatterContext";
import { ChatStoreProvider } from "./ChatStore";
import { Conversations } from "./Conversations";
import { TitleContext, type ShellTitle } from "./ShellTitle";
import { WaitingProvider } from "./WaitingContext";

// The rest of the app, at the bottom of the menu (they need an account).
const NAV = [
  // Circle Intelligence hidden for now (owner, 2026-12-17); the page stays at /circle.
  { href: "/connectors", label: "Connectors", Icon: PlugIcon },
  { href: "/channels", label: "Channels", Icon: SmartphoneIcon },
  { href: "/settings", label: "Settings", Icon: SettingsIcon },
] as const;

function isActive(pathname: string, href: string): boolean {
  const here = pathname.replace(/\/$/, "") || "/";
  return href === "/" ? here === "/" : here === href || here.startsWith(`${href}/`);
}

const TITLES: Record<string, string> = {
  "/": "Chat with Wi",
  "/circle": "Circle Intelligence",
  "/connectors": "Connectors",
  "/channels": "Channels",
  "/settings": "Settings",
  "/expert": "Become an expert",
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

const COLLAPSED_KEY = "wi.menu.collapsed";

/** The owner's demo-expert inbox (wi_web_service/expert_gate/demo_inbox.py): a 404 for everyone else. */
function useDemoInboxOwner(enabled: boolean): boolean {
  const [owner, setOwner] = useState(false);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    fetch("/api/demo-inbox", { credentials: "same-origin", cache: "no-store" })
      .then((r) => live && setOwner(r.ok), () => {});
    return () => {
      live = false;
    };
  }, [enabled]);
  return owner;
}

/** Already signed in on the sign-in address the expert app sent them to (/?signup&next=/experts/...):
 *  straight back there, without the dialog. */
function BackToExpertApp() {
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (!params.has("signup")) return;
    const next = nextAfterSignUp();
    if (next !== "/") window.location.replace(next);
  }, []);
  return null;
}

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
  external = false,
}: {
  href: string;
  label: string;
  Icon: (props: { size?: number }) => ReactNode;
  collapsed: boolean;
  onNavigate?: () => void;
  badge?: number;
  external?: boolean;
}) {
  const pathname = usePathname();
  const active = isActive(pathname, href);
  const Anchor = external ? "a" : Link;
  return (
    <li>
      <Anchor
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
      </Anchor>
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
  const member = isMember(me);
  const experts = useExpertChats(member);
  const demoInbox = useDemoInboxOwner(member);
  // The expert sign-up page is itself the sign-up: no second "Sign up" box beside it.
  const pathname = usePathname();
  const signingUpAsExpert = pathname === "/expert" || pathname.startsWith("/expert/");
  const shownExperts = experts;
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

      {/* Conversations and experts scroll; the links and account below stay put. */}
      <div className={cn("-mx-1 flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-1", collapsed && "items-center")}>
      {member && !collapsed ? (
        // One conversation per topic, past ones listed (owner, 2026-12-29).
        <div className="flex flex-col gap-4">
          <Conversations onNavigate={onNavigate} />
        </div>
      ) : (
        <ul className={cn("m-0 flex list-none flex-col gap-px p-0", collapsed && "items-center")}>
          <NavRow href="/" label="Chat with Wi" Icon={MessageCircleIcon} collapsed={collapsed} onNavigate={onNavigate} />
        </ul>
      )}



      {member && !collapsed && shownExperts.length > 0 && (
        <section aria-label="Experts" className="flex flex-col gap-px">
          <h2 className="m-0 px-2 pb-1.5 text-xs font-medium text-text-muted">Experts</h2>
          <ul className="m-0 flex list-none flex-col gap-px p-0">
            {shownExperts.map((e) => {
              return (
                <li key={e.id}>
                  <Link
                    href={expertChatHref(e.id)}
                    onClick={onNavigate}
                    className="flex h-10 items-center gap-2.5 rounded-md px-2 text-sm text-text-secondary no-underline hover:bg-surface-sunk hover:text-ink lg:h-8"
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
      </div>

      {member && (
        <ul className={cn("m-0 flex list-none flex-col gap-px p-0", collapsed && "items-center")}>
          {NAV.map((item) => (
            <NavRow key={item.href} {...item} collapsed={collapsed} onNavigate={onNavigate} />
          ))}
          {/* The owner's demo-expert inbox (owner, 2026-12-17): only the server's owners get it. */}
          {demoInbox && <NavRow href="/experts/demo-inbox" label="Demo inbox" Icon={InboxIcon} collapsed={collapsed} external />}
          {/* Expert view / User view (owner, 2026-12-16): the expert app is another app, so a full load. */}
          {/* An expert switches with User | Expert at the bottom (collapsed: this icon); everyone else can become one. */}
          {me?.is_expert ? (
            collapsed && <NavRow href="/experts/me" label="Expert view" Icon={AwardIcon} collapsed={collapsed} external />
          ) : (
            <NavRow href="/expert" label="Become an expert" Icon={AwardIcon} collapsed={collapsed} onNavigate={onNavigate} />
          )}
        </ul>
      )}

      {/* The bottom of the menu, the same in the expert app (Account.tsx): User | Expert, then the account. */}
      {me && !member ? (
        signingUpAsExpert ? null : <SignInBox collapsed={collapsed} freeLeft={me.free_left} />
      ) : (
        <AccountChip person={me} collapsed={collapsed} onSignOut={async () => {
          await signOut();
          // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a wi_web_service page, not part of this app
          window.location.href = "/"; // back to the chat page, signed out (Sign in at the top)
        }} />
      )}
    </nav>
  );
}

function SignInBox({ collapsed, freeLeft }: { collapsed: boolean; freeLeft: number | null }) {
  if (collapsed) {
    return (
      <button type="button" onClick={openSignUp} aria-label="Sign up or sign in" title="Sign up or sign in"
         className="flex size-10 items-center justify-center rounded-md bg-brand-blue text-white hover:bg-brand-blue-hover">
        <LogInIcon size={16} />
      </button>
    );
  }
  return (
    <div className="flex flex-col gap-2.5 rounded-xl border border-border-subtle bg-surface-card p-3">
      <p className="caption m-0 text-text-secondary">
        <span className="font-medium text-ink">
          {freeLeft ? `${freeLeft} free ${freeLeft === 1 ? "message" : "messages"} left. ` : ""}
          Please sign in or sign up.
        </span>{" "}
        With Wi, experience AI that understands you and connects you with real experts to navigate life&apos;s
        important decisions.
      </p>
      {/* One WhatsApp code does both: an existing number signs in, a new one signs up. */}
      <div className="flex gap-2">
        <button type="button" onClick={openSignUp}
           className="inline-flex h-9 flex-1 items-center justify-center rounded-md border border-border-control px-3 text-sm font-medium text-ink hover:bg-surface-subtle">
          Sign in
        </button>
        <button type="button" onClick={openSignUp}
           className="inline-flex h-9 flex-1 items-center justify-center rounded-md bg-brand-blue px-3 text-sm font-medium text-white hover:bg-brand-blue-hover">
          Sign up
        </button>
      </div>
    </div>
  );
}

/** User | Expert: the expert app (/experts) is another app, so Expert is a full page load. */
function ViewSwitch() {
  return (
    <div role="group" aria-label="Switch view" className="mr-1.5 inline-flex shrink-0 rounded-pill bg-surface-subtle p-0.5 text-[13px] font-medium lg:mr-0">
      <span aria-current="page" className="rounded-pill bg-brand-blue px-3.5 py-1.5 text-white shadow-sm">User</span>
      <a href="/experts/chats" className="rounded-pill px-3.5 py-1.5 text-text-secondary no-underline hover:text-ink">Expert</a>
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
              <h1 className="m-0 min-w-0 truncate text-base font-semibold leading-6 text-ink">
                {custom.href ? (
                  <a href={custom.href} title="View profile" className="text-ink no-underline hover:underline">{custom.title}</a>
                ) : custom.title}
              </h1>
              {custom.subtitle && <span className="hidden truncate text-[13px] text-text-muted sm:inline">{custom.subtitle}</span>}
              {custom.pill && (
                <span className="tag inline-flex h-[22px] shrink-0 items-center rounded-pill bg-surface-subtle px-2 text-text-secondary">{custom.pill}</span>
              )}
            </div>
          ) : (
            <h1 className="m-0 min-w-0 flex-1 truncate text-base font-semibold leading-6 text-ink">{titleOf(pathname)}</h1>
          )}
          {/* User | Expert for experts; Become an expert for everyone else signed in (owner, 2026-12-16). */}
          {custom?.action && (
            <button type="button" onClick={custom.action.onClick}
                    className="mr-1.5 inline-flex h-9 shrink-0 items-center rounded-pill bg-brand-blue px-4 text-sm font-medium text-white hover:bg-brand-blue-hover lg:mr-0">
              {custom.action.label}
            </button>
          )}
          {me && isMember(me) && (me.is_expert ? <ViewSwitch /> : !custom?.action && (
            <a href="/expert" className="hidden h-9 items-center rounded-pill border border-border-control px-3.5 text-[13px] font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink sm:inline-flex">
              Become an expert
            </a>
          ))}
          {me && !isMember(me) && (
            <div className="flex items-center gap-1 pr-1.5 lg:pr-0">
              <button type="button" onClick={openSignUp} className="hidden h-9 items-center rounded-md px-3 text-sm font-medium text-text-secondary hover:bg-surface-subtle hover:text-ink sm:inline-flex">
                Sign in
              </button>
              <button type="button" onClick={openSignUp} className="inline-flex h-9 items-center rounded-pill bg-brand-blue px-4 text-sm font-medium text-white hover:bg-brand-blue-hover">
                Get started
              </button>
            </div>
          )}
        </header>
        <TitleContext.Provider value={setCustom}>{children}</TitleContext.Provider>
        {me && !isMember(me) && <SignUpDialog />}
        {me && isMember(me) && <BackToExpertApp />}
      </div>
    </div>
  );
}

/** The chat store, reading the web chats list once the user is a member. */
function MemberChatStore({ children }: { children: ReactNode }) {
  const { me } = useChatter();
  return <ChatStoreProvider enabled={isMember(me)}>{children}</ChatStoreProvider>;
}

export function WiShell({ children }: { children: ReactNode }) {
  return (
    <ChatterProvider>
      <WaitingProvider>
        <MemberChatStore>
          <Frame>{children}</Frame>
        </MemberChatStore>
      </WaitingProvider>
    </ChatterProvider>
  );
}
