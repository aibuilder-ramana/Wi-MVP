"use client";
// The frame of the chats area's tab screens (Chats, Twin, Profile, Settings): header with
// only the title (no logo; the chat list passes its own header), the footer by role, and the session rules in one place.
//   - no session            -> /login?next=<where you were>
//   - chats off (404)       -> a short "not available" message
//   - `expertOnly` + a user -> /chats
// It also holds the tab's realtime stream open (useChatEvents) and shows "Connecting…" when it is down.
import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { Button, Callout, Screen, ScreenHeader, Spinner, type MenuItem } from "@/components/ui";
import { loginPathFor } from "@/lib/chats/next";
import { refreshSession, useSession, type SessionState } from "@/lib/chats/session";
import { useChatEvents } from "@/lib/chats/use-events";
import { AppTabBar, type TabId } from "./AppTabBar";
import { DemoBanner } from "./DemoBanner";
import { LiveConnection } from "./LiveConnection";
import { ViewSwitch } from "./ViewSwitch";

/** Redirects to the login when there is no session. Returns the session for the screen to read. */
export function useRequireSession(): SessionState {
  const router = useRouter();
  const session = useSession();
  useEffect(() => {
    if (session.status === "signed_out") {
      router.replace(loginPathFor(window.location.pathname + window.location.search));
    }
  }, [session.status, router]);
  return session;
}

export function AppShell({
  title,
  active,
  expertOnly = false,
  header,
  menuItems,
  flush = false,
  detail,
  wide = false,
  children,
}: {
  /** The header label: only the title ("Twin", "Profile", "Settings"). */
  title: string;
  /** The footer's active tab. Omit it on screens without footer (chat, expert profile). */
  active?: TabId;
  /** Twin and Settings: a plain user is sent to the chat list. */
  expertOnly?: boolean;
  /** Replaces the title header (the chat list has its own: logo + ⋮, or the selection bar). */
  header?: ReactNode;
  /** The screen's ⋮, passed to the default title header (ignored when `header` replaces it). */
  menuItems?: MenuItem[];
  /** Edge-to-edge content (the chat list's rows). */
  flush?: boolean;
  /** A wide screen: the pane on the right (the open chat). */
  detail?: ReactNode;
  /** A dashboard: the wider column (Screen's `wide`). */
  wide?: boolean;
  children: ReactNode;
}) {
  const router = useRouter();
  const session = useRequireSession();
  const blocked = expertOnly && session.status === "ready" && !session.isExpert;
  // The tab's one realtime stream (shared by every screen of the area; see use-events.ts).
  useChatEvents(session.status === "ready");

  useEffect(() => {
    if (blocked) router.replace("/chats");
  }, [blocked, router]);

  if (session.status !== "ready" || blocked) {
    return (
      <Screen header={header ?? <ScreenHeader label={title} logo={false} menuItems={menuItems} />} flush={flush} wide={wide}>
        <div className="flex flex-1 flex-col items-center justify-center gap-4">
          {session.status === "error" ? (
            <>
              <Callout variant="consent">{session.error}</Callout>
              <Button onClick={() => void refreshSession()}>Try again</Button>
            </>
          ) : session.status === "unavailable" ? (
            <Callout variant="consent">Chats aren&apos;t available yet.</Callout>
          ) : (
            <Spinner size={24} className="text-brand-blue" />
          )}
        </div>
      </Screen>
    );
  }

  return (
    <Screen
      header={
        <>
          <DemoBanner />
          {header ?? <ScreenHeader label={title} logo={false} menuItems={menuItems} />}
          {session.isExpert && <ViewSwitch />}
          <LiveConnection />
        </>
      }
      nav={active && <AppTabBar active={active} />}
      flush={flush}
      detail={detail}
      wide={wide}
    >
      {children}
    </Screen>
  );
}
