"use client";
// The frame of the chats area's tab screens (Chats, Twin, Profile, Settings): header with
// the title, the footer by role, and the session rules in one place.
//   - no session            -> /login?next=<where you were>
//   - chats off (404)       -> a short "not available" message
//   - `expertOnly` + a user -> /chats
// It also holds the tab's realtime stream open (useChatEvents) and shows "Connecting…" when it is down.
import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { Button, Callout, Screen, ScreenHeader, Spinner } from "@/components/ui";
import { loginPathFor } from "@/lib/chats/next";
import { refreshSession, useSession, type SessionState } from "@/lib/chats/session";
import { useChatEvents } from "@/lib/chats/use-events";
import { AppTabBar, type TabId } from "./AppTabBar";
import { LiveConnection } from "./LiveConnection";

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
  children,
}: {
  /** The header label: only the title ("Twin", "Profile", "Settings"). */
  title: string;
  /** The footer's active tab. Omit it on screens without footer (chat, expert profile). */
  active?: TabId;
  /** Twin and Settings: a plain user is sent to the chat list. */
  expertOnly?: boolean;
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
      <Screen header={<ScreenHeader label={title} />}>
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
          <ScreenHeader label={title} />
          <LiveConnection />
        </>
      }
      nav={active && <AppTabBar active={active} />}
    >
      {children}
    </Screen>
  );
}
