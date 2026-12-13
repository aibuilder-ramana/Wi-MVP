"use client";
// One chat (`/chat?c={id}`; `c=wi` is the user's conversation with Wi, read-only: D35). The id is in the
// query string because the export is static. No footer: the chat screens have their own header.
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ChatView, NotAvailable } from "@/components/app/ChatView";
import { WiChat } from "@/components/app/WiChat";
import {
  ChatHeaderSkeleton,
  ChatScreen,
  ComingSoon,
  MessageCircleIcon,
  Screen,
  ScreenHeader,
  Spinner,
} from "@/components/ui";
import { getChats } from "@/lib/api/chats";
import { useSession } from "@/lib/chats/session";
import { useExpert } from "@/lib/expert/store";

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
  return <ChatGate key={chatId} chatId={chatId} />;
}

/** V2 (D42): a chat where the signed-in expert is the expert is not open yet. */
function ChatGate({ chatId }: { chatId: string }) {
  const router = useRouter();
  const session = useSession();
  const features = useExpert().expert?.features;
  const v2Expert = session.status === "ready" && session.isExpert && Boolean(features?.onboarding_v2);
  const [role, setRole] = useState<"loading" | "expert" | "other" | "missing">("loading");

  useEffect(() => {
    if (!v2Expert) return;
    let active = true;
    getChats()
      .then(({ chats }) => {
        if (!active) return;
        const chat = chats.find((row) => row.id === chatId);
        setRole(chat ? (chat.role === "expert" ? "expert" : "other") : "missing");
      })
      .catch(() => active && setRole("missing"));
    return () => {
      active = false;
    };
  }, [v2Expert, chatId]);

  if (!v2Expert) return <ChatView key={chatId} chatId={chatId} />;
  if (role === "loading") return <ChatLoading />;
  if (role === "expert") {
    return (
      <Screen header={<ScreenHeader label="Chats" logo={false} onBack={() => router.push("/chats")} backLabel="Back to chats" />}>
        <ComingSoon icon={<MessageCircleIcon />} title="Chat" />
      </Screen>
    );
  }
  if (role === "missing") return <NotAvailable onBack={() => router.push("/chats")} />;
  return <ChatView key={chatId} chatId={chatId} />;
}

