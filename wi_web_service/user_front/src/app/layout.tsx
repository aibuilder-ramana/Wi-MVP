import type { Metadata, Viewport } from "next";
import Script from "next/script";
// Fonts are self-hosted from npm, so the app runs and builds without internet access.
import "@fontsource/manrope/400.css";
import "@fontsource/manrope/500.css";
import "@fontsource/manrope/600.css";
import "@fontsource/manrope/700.css";
import "./globals.css";
import { WiShell } from "@/components/wi/WiShell";

export const metadata: Metadata = {
  title: "Wi",
  description: "Chat with Wi - the same Wi as on WhatsApp.",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  // The on-screen keyboard shrinks the page, so the message box stays above it.
  interactiveWidget: "resizes-content",
  // ds-allow: metadata cannot read CSS variables
  themeColor: "#FDFBF8", // = --surface-card, the chat's background (metadata cannot read CSS vars)
};

/** Chat with Wi (the same conversation as WhatsApp), Circle Intelligence, connectors, channels and settings. */
export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="antialiased">
      <body>
        <WiShell>{children}</WiShell>
        <Script type="module" src="/static/google-connect/dialog.js" />
      </body>
    </html>
  );
}
