"use client";
// design-system/components/ChatListHeader/README.md
// The chat list's normal header: the screen's name on the left, the ⋮ menu on the right
// (the Wi mark and the User | Expert switch are in the app's common header, AppTopBar).
// In selection mode SelectionBar replaces it.
import { Menu, type MenuItem } from "./Menu";

export function ChatListHeader({ menuItems = [] }: { menuItems?: MenuItem[] }) {
  return (
    <header className="flex min-h-16 items-center justify-between border-b border-border-subtle bg-surface-card pr-2 pl-4 lg:pl-8">
      <h1 className="m-0 text-[17px] font-semibold tracking-[-0.01em] text-ink">Chats</h1>
      <Menu items={menuItems} label="Chat list options" />
    </header>
  );
}
