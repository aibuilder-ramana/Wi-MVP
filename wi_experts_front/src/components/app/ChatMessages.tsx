"use client";
// The bubbles of one chat, from the store's thread (src/lib/chats/store.ts): the server's messages in
// order, then the twin's spinner while its first reply is being asked for, then what I wrote that the
// server hasn't confirmed (clock, or "Tap to retry"). Viewer: the user (E14). E15 adds the expert's view.
import type { ReactNode } from "react";
import { Button, ChatBubble, ChatMarkdown, SystemMessage } from "@/components/ui";
import { retryChatMessage, type ChatThread } from "@/lib/chats/store";
import { formatBubbleTime, tickStatus } from "@/lib/chats/format";
import type { Message } from "@/lib/chats/types";

/** Plain text keeps its line breaks. */
function PlainText({ text }: { text: string }) {
  return <span className="min-w-0 break-words whitespace-pre-wrap">{text}</span>;
}

/** Is a twin's `pending` bubble already in the thread (so the optimistic one must go)? */
const hasPendingTwin = (messages: Message[]) => messages.some((m) => m.sender === "twin" && m.status === "pending");

/** The identity of the newest bubble, and whether it is mine: what the scroll behaviour watches. */
export function lastBubble(thread: ChatThread): { key: string | null; mine: boolean } {
  const outbox = thread.outbox[thread.outbox.length - 1];
  if (outbox) return { key: `out:${outbox.client_id}`, mine: true };
  if (thread.arriving && !hasPendingTwin(thread.messages)) return { key: "arriving", mine: false };
  const last = thread.messages[thread.messages.length - 1];
  return { key: last ? last.id : null, mine: last ? last.mine : false };
}

export function ChatMessages({
  chatId,
  thread,
  expertName,
  onInternalLink,
  onBook,
}: {
  chatId: string;
  thread: ChatThread;
  /** Shown above the twin's and the expert's bubbles. */
  expertName: string;
  onInternalLink: (path: string) => void;
  /** Opens the Consultations sheet (E16). Without it the button is shown but not available yet. */
  onBook?: () => void;
}) {
  const twinSender = { name: expertName };
  const items: ReactNode[] = [];

  for (const m of thread.messages) {
    if (m.sender === "system" || m.kind === "system") {
      items.push(<SystemMessage key={m.id}>{m.body}</SystemMessage>);
      continue;
    }
    const time = m.status === "pending" ? undefined : formatBubbleTime(m.created_at);
    if (m.sender === "user") {
      items.push(
        <ChatBubble key={m.id} from="me" time={time} ticks={tickStatus(m.ticks)}>
          <PlainText text={m.body} />
        </ChatBubble>,
      );
    } else if (m.sender === "twin") {
      const offer = m.meta.offer_one_to_one === true;
      items.push(
        <ChatBubble
          key={m.id}
          from="them"
          variant="twin"
          sender={twinSender}
          thinking={m.status === "pending"}
          time={time}
          footer={
            offer ? (
              // TODO(E16): onBook opens the Consultations sheet; until then the button is not available.
              <Button variant="secondary" size="compact" disabled={!onBook} onClick={onBook}>
                Book a consultation
              </Button>
            ) : undefined
          }
        >
          {m.kind === "slots" ? <PlainText text={m.body} /> : <ChatMarkdown text={m.body} onInternalLink={onInternalLink} />}
        </ChatBubble>,
      );
    } else {
      items.push(
        <ChatBubble key={m.id} from="them" variant="expert-human" sender={twinSender} time={time}>
          <PlainText text={m.body} />
        </ChatBubble>,
      );
    }
  }

  // The user just arrived: the spinner is there before the server has even answered.
  if (thread.arriving && !hasPendingTwin(thread.messages)) {
    items.push(<ChatBubble key="arriving" from="them" variant="twin" sender={twinSender} thinking />);
  }

  for (const item of thread.outbox) {
    const failed = item.status === "failed";
    items.push(
      <ChatBubble
        key={`out:${item.client_id}`}
        from="me"
        time={formatBubbleTime(item.created_at)}
        ticks="sending"
        error={failed ? "Not sent. Tap to retry" : undefined}
        onClick={failed ? () => retryChatMessage(chatId, item.client_id) : undefined}
      >
        <PlainText text={item.body} />
      </ChatBubble>,
    );
  }

  return <>{items}</>;
}
