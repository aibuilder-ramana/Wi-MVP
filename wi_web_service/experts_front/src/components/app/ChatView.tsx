"use client";
// `/chat?c={id}` for a chat with an expert: loads the chat, handles the screen's states (loading, "This chat
// isn't available.", errors, signed out) and hands a loaded chat to the view of my role.
// It is not inside AppShell (no footer, its own header), so it does what AppShell does itself: the sign-in
// redirect and the tab's realtime stream.
import { useRouter } from "next/navigation";
import { useContext, useEffect } from "react";
import { Button, Callout, ChatHeaderSkeleton, ChatPane, ChatScreen, Spinner } from "@/components/ui";
import { closeChat, openChat, useChatThread } from "@/lib/chats/store";
import { useChatEvents } from "@/lib/chats/use-events";
import { refreshSession } from "@/lib/chats/session";
import { useRequireSession } from "./AppShell";
import { LiveConnection } from "./LiveConnection";
import { UserChat } from "./UserChat";
import { ExpertChat } from "./ExpertChat";

function Centered({ children }: { children: React.ReactNode }) {
  return <div className="flex flex-1 flex-col items-center justify-center gap-4 p-5">{children}</div>;
}

export function NotAvailable({ onBack }: { onBack: () => void }) {
  return (
    <ChatScreen header={<ChatHeaderSkeleton onBack={onBack} />}>
      <Centered>
        <Callout variant="consent">This chat isn&apos;t available.</Callout>
        <Button onClick={onBack}>Back to chats</Button>
      </Centered>
    </ChatScreen>
  );
}

export function ChatView({ chatId }: { chatId: string }) {
  const router = useRouter();
  const session = useRequireSession();
  useChatEvents(session.status === "ready");
  const thread = useChatThread(chatId);
  const pane = useContext(ChatPane);
  const back = () => (pane ? pane.close() : router.push("/chats"));

  // The chat starts loading with the session check, not after it: the first arrival is time-critical.
  useEffect(() => {
    void openChat(chatId);
    return () => closeChat(chatId);
  }, [chatId]);

  if (session.status === "unavailable") {
    return (
      <ChatScreen header={<ChatHeaderSkeleton onBack={back} />}>
        <Centered>
          <Callout variant="consent">Chats aren&apos;t available yet.</Callout>
        </Centered>
      </ChatScreen>
    );
  }
  if (thread?.status === "not_found") return <NotAvailable onBack={back} />;

  // The user's side of a chat with an expert lives in the user app (owner, 2026-12-17:
  // "I'm not the expert here"): a link to it - a WhatsApp /c/ link, an old card - goes there.
  if (thread?.status === "ready" && thread.detail?.chat.role === "user") return <ToUserApp chatId={chatId} />;

  if (thread?.status === "ready" && thread.detail) {
    return thread.detail.chat.role === "user" ? (
      <UserChat chatId={chatId} thread={thread} detail={thread.detail} />
    ) : (
      <ExpertChat chatId={chatId} thread={thread} detail={thread.detail} />
    );
  }

  if (thread?.status === "error" || session.status === "error") {
    return (
      <ChatScreen header={<ChatHeaderSkeleton onBack={back} />} banner={<LiveConnection />}>
        <Centered>
          <Callout variant="consent">
            {session.status === "error" ? session.error : "We couldn't load this chat."}
          </Callout>
          <Button
            onClick={() => {
              if (session.status === "error") void refreshSession();
              void openChat(chatId);
            }}
          >
            Try again
          </Button>
        </Centered>
      </ChatScreen>
    );
  }

  return (
    <ChatScreen header={<ChatHeaderSkeleton onBack={back} />} banner={<LiveConnection />}>
      <Centered>
        <Spinner size={24} className="text-brand-blue" />
      </Centered>
    </ChatScreen>
  );
}

/** Opens the user app's chat with this expert (a full load: another app). */
function ToUserApp({ chatId }: { chatId: string }) {
  useEffect(() => {
    window.location.replace(`/expert-chat?chat=${encodeURIComponent(chatId)}`);
  }, [chatId]);
  return (
    <ChatScreen header={<ChatHeaderSkeleton onBack={() => {}} />}>
      <Centered>
        <Spinner size={24} className="text-brand-blue" />
      </Centered>
    </ChatScreen>
  );
}
