// design-system/components/ChatListHeader/README.md
// The chat list's normal header: the Wi logo on the left, the ⋮ menu on the right.
// In selection mode SelectionBar replaces it.
import { Logo } from "./Logo";
import { Menu, type MenuItem } from "./Menu";

export function ChatListHeader({ menuItems = [] }: { menuItems?: MenuItem[] }) {
  return (
    <header className="flex min-h-16 items-center justify-between border-b border-border-subtle bg-surface-card pr-2 pl-4">
      <Logo size={32} />
      <Menu items={menuItems} label="Chat list options" />
    </header>
  );
}
