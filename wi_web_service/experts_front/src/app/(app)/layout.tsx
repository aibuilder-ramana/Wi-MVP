"use client";
// The expert app's frame (owner, 2026-12-17: "only the sub part of the screen
// should change"). It stays mounted across every page of the app: the menu on a
// wide screen, the tab bar on a phone, the demo banner and the connection strip.
// A page renders only its own content (ui/Screen.tsx in the app frame), so a
// navigation swaps the content and nothing else.
//
// Who may be here is decided once, here: signed out -> the user app's WhatsApp
// sign-in, back to this page after; no expert side yet -> /expert.
import { useEffect, useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { Callout, Spinner } from "@/components/ui";
import { AppFrame, TopBarSlot } from "@/components/ui/Screen";
import { AppTabBar, tabForPath } from "@/components/app/AppTabBar";
import { DemoBanner } from "@/components/app/DemoBanner";
import { ExpertSidebar } from "@/components/app/ExpertSidebar";
import { LiveConnection } from "@/components/app/LiveConnection";
import { AppTopBar } from "@/components/app/AppTopBar";
import { leaveForSignIn, leaveForSignUp } from "@/lib/expert/leave";
import { useSession } from "@/lib/chats/session";
import { useChatEvents } from "@/lib/chats/use-events";
import { useExpert } from "@/lib/expert/store";

export default function ExpertAppLayout({ children }: { children: ReactNode }) {
  const session = useSession();
  const expert = useExpert();
  const pathname = usePathname() ?? "";
  // The app's one realtime stream, open for as long as the app is.
  useChatEvents(session.status === "ready");

  const signedOut = session.status === "signed_out" || expert.status === "signed_out";
  const notAnExpert = expert.status === "no_expert" || expert.expert?.lifecycle === "onboarding"
    || (session.status === "ready" && !session.isExpert);
  useEffect(() => {
    if (signedOut) leaveForSignIn();
    else if (notAnExpert && expert.status !== "loading") leaveForSignUp();
  }, [signedOut, notAnExpert, expert.status]);

  const ready = session.status === "ready" && expert.status === "ready" && !notAnExpert;
  const tab = tabForPath(pathname);
  // Where a tab screen puts its name and ⋮ (the common header).
  const [slot, setSlot] = useState<HTMLElement | null>(null);

  return (
    <AppFrame.Provider value>
    <TopBarSlot.Provider value={tab ? slot : null}>
      <div data-side="expert" className="flex h-dvh w-full bg-surface-page text-ink">
        <aside className="hidden w-[248px] shrink-0 border-r border-border-subtle bg-surface-side lg:flex">
          <ExpertSidebar />
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          {/* The common header: every page on a wide screen; a phone's tab screens (a chat or an editor has the whole screen). */}
          <div className={tab ? undefined : "hidden lg:block"}><AppTopBar slotRef={setSlot} /></div>
          <DemoBanner />
          <LiveConnection />
          <div className="flex min-h-0 flex-1">
            {ready ? children : (
              <div className="flex flex-1 items-center justify-center p-6">
                {session.status === "unavailable" ? <Callout variant="consent">Chats aren&apos;t available yet.</Callout>
                  : session.status === "error" ? <Callout variant="consent">{session.error}</Callout>
                    : <Spinner size={24} className="text-brand-blue" />}
              </div>
            )}
          </div>
          {/* A phone: the tabs on the tab screens only (a chat or an editor has the whole screen). */}
          {tab && <div className="lg:hidden"><AppTabBar active={tab} /></div>}
        </div>
      </div>
    </TopBarSlot.Provider>
    </AppFrame.Provider>
  );
}
