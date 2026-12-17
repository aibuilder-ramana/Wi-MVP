"use client";
// A tab screen's content inside the expert app (app/(app)/layout.tsx owns the
// menu, the tab bar, the banners and who may be here): the title header with the
// screen's ⋮, or the screen's own header, then the content.
import type { ReactNode } from "react";
import { Screen, ScreenHeader, type MenuItem } from "@/components/ui";

export function AppShell({
  title,
  header,
  menuItems,
  flush = false,
  detail,
  wide = false,
  children,
}: {
  /** The header label: only the title ("Twin", "Profile", "Settings"). */
  title: string;
  /** Kept for the call sites; the layout knows the tab from the address. */
  active?: string;
  /** Kept for the call sites; the layout decides who may be here. */
  expertOnly?: boolean;
  /** Replaces the title header (the chat list has its own). */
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
  return (
    <Screen header={header ?? <ScreenHeader label={title} logo={false} menuItems={menuItems} />}
            flush={flush} detail={detail} wide={wide}>
      {children}
    </Screen>
  );
}
