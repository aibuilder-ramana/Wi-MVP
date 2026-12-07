"use client";
// One chat (`/chat?c={id}`; `c=wi` is the Wi agent, E19). The id is in the query string because the
// export is static (01-tecnica.md §10.1). No footer: the chat screens have their own header.
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { AppShell } from "@/components/app/AppShell";
import { ChatView, NotAvailable } from "@/components/app/ChatView";
import { ChatHeaderSkeleton, ChatScreen, Spinner } from "@/components/ui";

export default function Chat() {
  return (
    <Suspense fallback={<ChatLoading />}>
      <ChatRoute />
    </Suspense>
  );
}

function ChatLoading() {
  return (
    <ChatScreen header={<ChatHeaderSkeleton onBack={() => {}} />}>
      <div className="flex flex-1 items-center justify-center">
        <Spinner size={24} className="text-brand-blue" />
      </div>
    </ChatScreen>
  );
}

function ChatRoute() {
  const router = useRouter();
  const chatId = useSearchParams().get("c") ?? "";
  if (chatId === "wi") return <WiChatPlaceholder />;
  if (!chatId) return <NotAvailable onBack={() => router.push("/chats")} />;
  return <ChatView key={chatId} chatId={chatId} />;
}

// TODO(E19): the chat with the Wi agent.
function WiChatPlaceholder() {
  return (
    <AppShell title="Wi">
      <p className="body m-0 text-text-secondary">Coming soon</p>
      <Link href="/chats">Back to chats</Link>
    </AppShell>
  );
}
