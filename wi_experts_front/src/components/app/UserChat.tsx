"use client";
// One chat as the user sees it (00-producto.md §5.3, §6): header with ⋮, the bubbles, the twin's status
// strip and the composer. Reads only from the store; the first arrival (spinner at once, then the twin's
// reply) is the store's `maybeArrive` (src/lib/chats/store.ts), drawn by ChatMessages.
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import {
  ChatHeader,
  ChatScreen,
  Composer,
  MessageList,
  NewMessagesButton,
  Spinner,
  type MenuItem,
} from "@/components/ui";
import {
  loadOlderMessages,
  notifyTyping,
  sendChatMessage,
  stopTyping,
  useTyping,
  type ChatThread,
} from "@/lib/chats/store";
import { useMarkRead } from "@/lib/chats/use-mark-read";
import { useThreadScroll } from "@/lib/chats/use-thread-scroll";
import type { ChatDetail } from "@/lib/chats/types";
import { ChatMessages, lastBubble } from "./ChatMessages";
import { ConsultationsSheet } from "./ConsultationsSheet";
import { LiveConnection } from "./LiveConnection";
import { openInternalLink } from "./open-link";

type Detail = Omit<ChatDetail, "messages" | "has_more">;

/** The system lines that say who answers: the latest one wins. */
const ANSWER_EVENTS = new Set(["twin_paused", "twin_resumed", "twin_done"]);

/**
 * "{First name} will reply personally." (00 §5.3, §6.4–§6.5): the twin is paused or has said its last message.
 * The latest "who answers" line of the thread decides (it also covers what happens while the chat is open);
 * with none in view, what the server said when the chat loaded.
 */
export function twinStripVisible(thread: ChatThread, detail: Detail): boolean {
  for (let i = thread.messages.length - 1; i >= 0; i--) {
    const m = thread.messages[i];
    const event = m.sender === "system" && typeof m.meta.event === "string" ? m.meta.event : null;
    if (event && ANSWER_EVENTS.has(event)) return event !== "twin_resumed";
  }
  return !detail.twin.effective;
}

export function UserChat({ chatId, thread, detail }: { chatId: string; thread: ChatThread; detail: Detail }) {
  const router = useRouter();
  const typing = useTyping(chatId);
  const { expert } = detail;
  const [sheetOpen, setSheetOpen] = useState(false);

  const last = lastBubble(thread);
  const { scrollRef, onScroll, atBottom, hasNew, scrollToBottom } = useThreadScroll({
    ready: true,
    lastKey: last.key,
    lastIsMine: last.mine,
    firstKey: thread.messages.length ? thread.messages[0].seq : null,
    hasOlder: thread.hasMore,
    onNearTop: () => void loadOlderMessages(chatId),
  });

  useMarkRead(chatId, thread, atBottom);

  const typingNow = thread.arriving || (typing !== undefined && (typing.who === "twin" || typing.who === "expert"));

  const menuItems: MenuItem[] = useMemo(
    () => [
      { id: "profile", label: "Expert profile", onSelect: () => router.push(`/expert?c=${encodeURIComponent(chatId)}`) },
      { id: "consultations", label: "Consultations", onSelect: () => setSheetOpen(true) },
    ],
    [router, chatId],
  );

  return (
    <>
      <ChatScreen
        header={
          <ChatHeader
            variant="user"
            name={expert.name}
            avatarSrc={expert.avatar.url ?? undefined}
            headline={expert.headline ?? undefined}
            typing={typingNow}
            menuItems={menuItems}
            onBack={() => router.push("/chats")}
          />
        }
        banner={<LiveConnection />}
        composer={
          <Composer
            placeholder="Message"
            notice={twinStripVisible(thread, detail) ? `${expert.first_name} will reply personally.` : undefined}
            onChange={(text) => (text.trim() ? notifyTyping(chatId) : stopTyping(chatId))}
            onSend={(text) => {
              stopTyping(chatId);
              sendChatMessage(chatId, text);
            }}
          />
        }
      >
        <MessageList
          scrollRef={scrollRef}
          onScroll={onScroll}
          label={`Chat with ${expert.name}`}
          top={
            thread.hasMore ? (
              <div className="flex h-6 shrink-0 items-center justify-center text-text-muted">
                {thread.loadingOlder && <Spinner size={16} />}
              </div>
            ) : undefined
          }
          floating={hasNew ? <NewMessagesButton onClick={scrollToBottom} /> : undefined}
        >
          <ChatMessages
            chatId={chatId}
            thread={thread}
            viewer="user"
            expertName={expert.name}
            onInternalLink={(path) => openInternalLink(router, path)}
            onBook={() => setSheetOpen(true)}
          />
        </MessageList>
      </ChatScreen>
      <ConsultationsSheet
        chatId={chatId}
        firstName={expert.first_name}
        open={sheetOpen}
        onOpenChange={setSheetOpen}
        // Asked for something: show the twin's answer even if I was reading further up.
        onBooked={() => requestAnimationFrame(scrollToBottom)}
      />
    </>
  );
}
