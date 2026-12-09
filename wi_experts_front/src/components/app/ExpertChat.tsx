"use client";
// One chat as the expert sees it: the user on the left; the twin ("AI twin") and
// me on the right; the twin switch in the header; me writing in person (the server turns the twin off in
// this chat, P2). Same frame, list and scroll as UserChat; reads only from the store.
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ChatHeader, ChatScreen, Composer, MessageList, NewMessagesButton, NO_NAME, Spinner } from "@/components/ui";
import {
  loadOlderMessages,
  notifyTyping,
  sendChatMessage,
  setChatTwinEnabled,
  stopTyping,
  useTyping,
  type ChatThread,
} from "@/lib/chats/store";
import { useMarkRead } from "@/lib/chats/use-mark-read";
import { useThreadScroll } from "@/lib/chats/use-thread-scroll";
import type { ChatDetail } from "@/lib/chats/types";
import { CorrectionSheet, type CorrectionRequest } from "./twin/CorrectionSheet";
import { ChatMessages, lastBubble } from "./ChatMessages";
import { LiveConnection } from "./LiveConnection";
import { openInternalLink } from "./open-link";

type Detail = Omit<ChatDetail, "messages" | "has_more">;

export const TWIN_PAUSED_EVERYWHERE = "Your AI twin is paused in all chats";
export const TWIN_FINISHED = "Your AI twin already sent its last message in this chat";

/**
 * The twin switch of this chat, from the row the server keeps current (`chat.twin`, refreshed by the `chat`
 * event and by the answer of the switch itself). `on` is the effective state (00 §6.4); when the switch can't
 * change anything, `why` says so.
 */
export function twinSwitch(thread: ChatThread, detail: Detail): { on: boolean; disabled: boolean; why: string | null } {
  const twin = detail.chat.twin;
  if (!twin) return { on: false, disabled: true, why: null };
  if (!twin.global_enabled) return { on: false, disabled: true, why: TWIN_PAUSED_EVERYWHERE };
  // It said its last message here: the switch has nothing left to hand over or take back.
  const finished =
    (twin.enabled && !twin.effective) ||
    thread.messages.some((m) => m.sender === "system" && m.meta.event === "twin_done");
  if (finished) return { on: false, disabled: true, why: TWIN_FINISHED };
  return { on: twin.effective, disabled: false, why: null };
}

export function ExpertChat({ chatId, thread, detail }: { chatId: string; thread: ChatThread; detail: Detail }) {
  const router = useRouter();
  const typing = useTyping(chatId);
  const [toggling, setToggling] = useState<boolean | null>(null);
  const [correction, setCorrection] = useState<CorrectionRequest | null>(null);
  const { user, expert } = detail;
  const userName = user.name ?? NO_NAME;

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

  const twin = twinSwitch(thread, detail);
  const changeTwin = (on: boolean) => {
    setToggling(on);
    // The answer brings the chat's new state (and the system line); a failure leaves the switch where it was.
    void setChatTwinEnabled(chatId, on)
      .catch(() => {})
      .finally(() => setToggling(null));
  };

  return (
    <ChatScreen
      header={
        <ChatHeader
          variant="expert"
          name={userName}
          avatarSrc={user.avatar.url ?? undefined}
          typing={typing?.who === "user"}
          twin={{ on: toggling ?? twin.on, disabled: twin.disabled || toggling !== null, onChange: changeTwin }}
          onBack={() => router.push("/chats")}
        />
      }
      banner={<LiveConnection />}
      composer={
        <Composer
          placeholder="Message"
          notice={twin.why ?? undefined}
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
        label={`Chat with ${userName}`}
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
          viewer="expert"
          expertName={expert.name}
          onInternalLink={(path) => openInternalLink(router, path)}
          onCorrect={(message, question) => setCorrection({
            question,
            wrongAnswer: message.body,
            origin: "chat_correct",
            chatMessageId: message.id,
          })}
        />
      </MessageList>
      {correction && (
        <CorrectionSheet
          request={correction}
          onClose={() => setCorrection(null)}
          onSaved={() => setCorrection(null)}
        />
      )}
    </ChatScreen>
  );
}
