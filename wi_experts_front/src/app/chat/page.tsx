"use client";
// One chat (`/chat?c={id}`; `c=wi` is the user's conversation with Wi, read-only: D35). The id is in the
// query string because the export is static. No footer: the chat screens have their own header.
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { ChatView, NotAvailable } from "@/components/app/ChatView";
import { WiChat } from "@/components/app/WiChat";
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
  if (chatId === "wi") return <WiChat />;
  if (!chatId) return <NotAvailable onBack={() => router.push("/chats")} />;
  return <ChatView key={chatId} chatId={chatId} />;
}

