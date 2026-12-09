"use client";
// The app's bottom navigation, by role: expert Chats | Twin | Profile | Settings,
// user Chats | Profile. Renders nothing until the session is known, and nothing when chats are off.
import { BotIcon, MessageCircleIcon, SettingsIcon, TabBar, UserIcon, type TabItem } from "@/components/ui";
import { useSession, type SessionState } from "@/lib/chats/session";

export type TabId = "chats" | "twin" | "me" | "settings";

/** What a future tab may need to decide whether it has content (Calendar, Tasks, Earnings). */
export interface TabCounts {
  needsYou?: number;
  today?: number;
  unread?: number;
}

const CHATS: TabItem = { id: "chats", label: "Chats", icon: <MessageCircleIcon />, href: "/chats" };
const TWIN: TabItem = { id: "twin", label: "Twin", icon: <BotIcon />, href: "/twin" };
const PROFILE: TabItem = { id: "me", label: "Profile", icon: <UserIcon />, href: "/me" };
const SETTINGS: TabItem = { id: "settings", label: "Settings", icon: <SettingsIcon />, href: "/settings" };

/** The tabs in order: the same four today; a tab with content of its own can be added here later. */
export function tabsFor(session: SessionState, counts: TabCounts): TabItem[] {
  void counts;  // no tab shows a count yet
  if (session.status !== "ready") return [];
  return session.isExpert ? [CHATS, TWIN, PROFILE, SETTINGS] : [CHATS, PROFILE];
}

export function AppTabBar({ active }: { active: TabId }) {
  const session = useSession();
  if (session.status !== "ready") return null;
  return <TabBar items={tabsFor(session, {})} activeId={active} />;
}
