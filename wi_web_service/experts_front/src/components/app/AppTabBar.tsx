"use client";
// The app's bottom navigation, by role. Without the calendar flag: expert
// Chats | Twin | Profile | Settings, user Chats | Profile. With it (D29):
// expert Chats | Twin | Calendar | Profile (Settings moves to Profile's ⋮).
// Renders nothing until the session is known, and nothing when chats are off.
import { BotIcon, CalendarIcon, MessageCircleIcon, SettingsIcon, TabBar, UserIcon, type TabItem } from "@/components/ui";
import type { FeaturesOut } from "@/lib/api/types";
import { useSession, type SessionState } from "@/lib/chats/session";
import { useExpert } from "@/lib/expert/store";

export type TabId = "chats" | "twin" | "me" | "settings" | "calendar";

/** What a future tab may need to decide whether it has content (Calendar, Tasks, Earnings). */
export interface TabCounts {
  needsYou?: number;
  today?: number;
  unread?: number;
  /** The Twin tab's badge: things to teach. */
  toTeach?: number;
}

const CHATS: TabItem = { id: "chats", label: "Chats", icon: <MessageCircleIcon />, href: "/chats" };
// Twin is shown as coming soon (owner, 2026-12-18), not opened yet.
const TWIN: TabItem = { id: "twin", label: "Twin", icon: <BotIcon />, href: "/twin", soon: true };
const CALENDAR: TabItem = { id: "calendar", label: "Calendar", icon: <CalendarIcon />, href: "/calendar" };
const PROFILE: TabItem = { id: "me", label: "Profile", icon: <UserIcon />, href: "/me" };
const SETTINGS: TabItem = { id: "settings", label: "Settings", icon: <SettingsIcon />, href: "/settings" };

/** The tabs in order. `features.calendar` (EXPERT_CALENDAR_ENABLED) swaps Settings for Calendar. */
export function tabsFor(session: SessionState, counts: TabCounts, features?: FeaturesOut | null): TabItem[] {
  if (session.status !== "ready") return [];
  if (!session.isExpert) return [CHATS, PROFILE];
  const toTeach = counts.toTeach ?? 0;
  const twin: TabItem = TWIN.soon ? TWIN : toTeach > 0
    ? { ...TWIN, badge: toTeach, badgeLabel: `${toTeach} to teach` }
    : TWIN;
  // Profile first (owner, 2026-12-29).
  return features?.calendar ? [PROFILE, CHATS, twin, CALENDAR] : [PROFILE, CHATS, twin, SETTINGS];
}

/** The tab a page belongs to, on the tab screens only (a phone shows the tab bar there).
 *  An open chat, an editor or a detail page has the whole screen: no tab. */
export function tabForPath(pathname: string): TabId | null {
  if (pathname === "/chats") return "chats";
  if (pathname === "/twin" || pathname.startsWith("/twin/")) return "twin";
  if (pathname === "/calendar" || pathname === "/calendar/past") return "calendar";
  if (pathname === "/me") return "me";
  if (pathname === "/settings") return "settings";
  return null;
}

export function AppTabBar({ active }: { active: TabId }) {
  const session = useSession();
  const features = useExpert().expert?.features;
  if (session.status !== "ready") return null;
  return (
    <TabBar
      items={tabsFor(session, { toTeach: session.me.twin?.to_teach ?? 0 }, features)}
      activeId={active}
    />
  );
}
