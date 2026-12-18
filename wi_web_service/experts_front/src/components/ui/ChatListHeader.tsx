"use client";
// design-system/components/ChatListHeader/README.md
// The chat list's normal header: the Wi logo on the left, the ⋮ menu on the right.
// In selection mode SelectionBar replaces it.
import { useContext } from "react";
import { Logo } from "./Logo";
import { HeaderEnd } from "./ScreenHeader";
import { Menu, type MenuItem } from "./Menu";

export function ChatListHeader({ menuItems = [] }: { menuItems?: MenuItem[] }) {
  const end = useContext(HeaderEnd);
  return (
    <header className="flex min-h-16 items-center justify-between border-b border-border-subtle bg-surface-card pr-2 pl-4 lg:pl-8">
      {/* A wide screen has the logo in the sidebar: the header names the screen. */}
      <Logo size={32} className="lg:hidden" />
      <h1 className="m-0 hidden text-[17px] font-semibold tracking-[-0.01em] text-ink lg:block">Chats</h1>
      <span className="flex items-center gap-1">
        {end}
        <Menu items={menuItems} label="Chat list options" />
      </span>
    </header>
  );
}
