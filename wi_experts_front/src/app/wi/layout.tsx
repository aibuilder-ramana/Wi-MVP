// The Wi web app: chat with Wi (the same conversation as WhatsApp), the
// connectors, the channels and the settings. Full width, unlike the 390px
// phone frames of the expert screens.
import type { Metadata } from "next";
import { WiShell } from "@/components/wi/WiShell";

export const metadata: Metadata = { title: "Wi" };

export default function WiLayout({ children }: { children: React.ReactNode }) {
  return <WiShell>{children}</WiShell>;
}
