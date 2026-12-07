"use client";
// The expert's side of a chat (the chat where I am the expert). Placeholder until E15.
import Link from "next/link";
import { AppShell } from "./AppShell";

export function ExpertChatPlaceholder() {
  return (
    <AppShell title="Chat">
      <p className="body m-0 text-text-secondary">Coming soon</p>
      <Link href="/chats">Back to chats</Link>
    </AppShell>
  );
}
