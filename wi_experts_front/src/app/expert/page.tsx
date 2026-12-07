"use client";
// An expert's public profile as the user sees it (`/expert?c={id}`). Placeholder until E16.
// No footer, like the chat screens.
import Link from "next/link";
import { AppShell } from "@/components/app/AppShell";

export default function ExpertProfile() {
  return (
    <AppShell title="Expert">
      <p className="body m-0 text-text-secondary">Coming soon</p>
      <Link href="/chats">Back to chats</Link>
    </AppShell>
  );
}
