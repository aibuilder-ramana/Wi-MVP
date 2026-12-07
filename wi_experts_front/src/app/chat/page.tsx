"use client";
// One chat (`/chat?c={id}`, or `c=wi` for the Wi agent). Placeholder until E14/E15/E19.
// No footer: the chat screens have their own header.
import Link from "next/link";
import { AppShell } from "@/components/app/AppShell";

export default function Chat() {
  return (
    <AppShell title="Chat">
      <p className="body m-0 text-text-secondary">Coming soon</p>
      <Link href="/chats">Back to chats</Link>
    </AppShell>
  );
}
