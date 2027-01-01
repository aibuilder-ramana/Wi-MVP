import type { Metadata, Viewport } from "next";
import Script from "next/script";
// Fonts are self-hosted from npm, so the app runs and builds without internet access.
import "@fontsource/manrope/400.css";
import "@fontsource/manrope/500.css";
import "@fontsource/manrope/600.css";
import "@fontsource/manrope/700.css";
import "./globals.css";
import "./keyframes.css";

export const metadata: Metadata = {
  title: "Wi Experts",
  description: "Wi Experts onboarding: expert experience v3",
  // Private demo: keep it out of search engines.
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  // Lets the bottom bars use the phone's safe area (`pb-safe`: TabBar, Composer, Sheet).
  viewportFit: "cover",
  // The on-screen keyboard shrinks the page (Chrome on Android), so a chat's composer stays above it.
  interactiveWidget: "resizes-content",
  // ds-allow: metadata cannot read CSS variables
  themeColor: "#F6F1E9", // = --surface-page (metadata cannot read CSS vars)
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="antialiased">
      <body>
        {/* Each screen fills the page: a phone, a tablet or a desktop (ui/Screen.tsx). */}
        <main className="flex min-h-dvh justify-center">{children}</main>
        <Script type="module" src="/static/google-connect/dialog.js" />
      </body>
    </html>
  );
}
