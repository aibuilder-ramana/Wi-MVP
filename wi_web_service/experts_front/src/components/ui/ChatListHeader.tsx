"use client";
// design-system/components/ChatListHeader/README.md
// The chat list's normal header: the screen's name on the left, the ⋮ menu on the right
// (the Wi mark and the User | Expert switch are in the app's common header, AppTopBar).
// In selection mode SelectionBar replaces it.
import { useContext } from "react";
import { createPortal } from "react-dom";
import { Menu, type MenuItem } from "./Menu";
import { TopBarSlot } from "./Screen";

export function ChatListHeader({ menuItems = [] }: { menuItems?: MenuItem[] }) {
  const slot = useContext(TopBarSlot);
  // In the app: "Chats" and ⋮ sit in the app's one header (AppTopBar).
  if (slot) {
    return createPortal(
      <>
        <h1 className="header-title m-0 min-w-0 flex-1 truncate text-ink">Chats</h1>
        <Menu items={menuItems} label="Chat list options" />
      </>,
      slot,
    );
  }
  return (
    <header className="flex min-h-16 items-center justify-between border-b border-border-subtle bg-surface-card pr-2 pl-4 lg:pl-8">
      <h1 className="m-0 text-[17px] font-semibold tracking-[-0.01em] text-ink">Chats</h1>
      <Menu items={menuItems} label="Chat list options" />
    </header>
  );
}
