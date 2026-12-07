"use client";
// The app's bottom navigation, by role (00-producto §5.8): expert Chats | Twin | Profile | Settings,
// user Chats | Profile. Renders nothing until the session is known, and nothing when chats are off.
import { BotIcon, MessageCircleIcon, SettingsIcon, TabBar, UserIcon, type TabItem } from "@/components/ui";
import { useSession } from "@/lib/chats/session";

export type TabId = "chats" | "twin" | "me" | "settings";

const CHATS: TabItem = { id: "chats", label: "Chats", icon: <MessageCircleIcon />, href: "/chats" };
const TWIN: TabItem = { id: "twin", label: "Twin", icon: <BotIcon />, href: "/twin" };
const PROFILE: TabItem = { id: "me", label: "Profile", icon: <UserIcon />, href: "/me" };
const SETTINGS: TabItem = { id: "settings", label: "Settings", icon: <SettingsIcon />, href: "/settings" };

export function AppTabBar({ active }: { active: TabId }) {
  const session = useSession();
  if (session.status !== "ready") return null;
  const items = session.isExpert ? [CHATS, TWIN, PROFILE, SETTINGS] : [CHATS, PROFILE];
  return <TabBar items={items} activeId={active} />;
}
