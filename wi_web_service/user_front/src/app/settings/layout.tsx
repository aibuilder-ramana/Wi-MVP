import type { ReactNode } from "react";
import { SettingsFrame } from "@/components/wi/SettingsShell";

// Shared by /settings and /settings/usage: the tab row stays, only the page under it swaps.
export default function SettingsLayout({ children }: { children: ReactNode }) {
  return <SettingsFrame>{children}</SettingsFrame>;
}
