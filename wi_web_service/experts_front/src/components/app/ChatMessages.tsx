"use client";
// The bubbles of one chat, from the store's thread (src/lib/chats/store.ts): the server's messages in
// order, then the twin's spinner while its first reply is being asked for, then what I wrote that the
// server hasn't confirmed (clock, or "Tap to retry"). Two viewers:
// the user sees its own bubbles on the right and the twin (as the expert, D23) and the expert on the left; the
// expert sees the user on the left and its own side (the twin, "AI twin", and itself) on the right, with the user's
// read ticks.
import { useState, type ReactNode } from "react";
import {
  Button,
  ChatBubble,
  ChatMarkdown,
  JoinCard,
  Menu,
  PencilIcon,
  SlotOptions,
  SystemMessage,
} from "@/components/ui";
import { useJoin } from "@/lib/calendar/use-join";
import { pickSlot, retryChatMessage, type ChatThread } from "@/lib/chats/store";
import { formatBubbleTime, tickStatus } from "@/lib/chats/format";
import { bookedText, deviceZone, inZone, readSlots } from "@/lib/chats/slots";
import type { Message } from "@/lib/chats/types";

/** Plain text keeps its line breaks. */
function PlainText({ text }: { text: string }) {
  return <span className="min-w-0 break-words whitespace-pre-wrap">{text}</span>;
}

/**
 * The three times inside a `slots` message. Tapping one asks the server (POST /slots/{id}); the answer replaces the
 * message (same id, now with `meta.picked`), so the buttons lock and the picked one is marked. Only the user
 * can pick: the expert sees the same times, locked.
 */
function SlotsFooter({ chatId, message, readOnly }: { chatId: string; message: Message; readOnly: boolean }) {
  // The user sees the server's labels (their zone); the expert, the same times in their own zone.
  const { options, timezone, picked, expired } = readOnly ? inZone(readSlots(message), deviceZone()) : readSlots(message);
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [error, setError] = useState<string | undefined>();

  const pick = async (optionId: string) => {
    setPendingId(optionId);
    setError(undefined);
    const result = await pickSlot(chatId, message.id, optionId);
    setPendingId(null);
    if (result === "slot_taken") setError("That time was just taken. Here are new times.");
    else if (result === "error") setError("We couldn't book that time. Please try again.");
  };

  return (
    <SlotOptions
      options={options}
      picked={picked}
      timezone={timezone}
      pendingId={pendingId}
      disabled={readOnly || expired}
      error={expired ? "These times are no longer available." : error}
      onPick={(id) => void pick(id)}
    />
  );
}

/** The Meet room under the twin's message: its state comes from the backend (D41), never from the text. */
function MeetFooter({ chatId, consultationId }: { chatId: string; consultationId: string }) {
  const join = useJoin(chatId, consultationId);
  if (!join) return null;
  return <JoinCard state={join.state} opensAt={join.opens_at} meetUrl={join.meet_url} compact />;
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
  viewer,
  expertName,
  onInternalLink,
  onBook,
  onCorrect,
}: {
  chatId: string;
  thread: ChatThread;
  /** Whose screen this is: decides the side of each bubble. */
  viewer: "user" | "expert";
  /** Shown above the twin's and the expert's bubbles. */
  expertName: string;
  onInternalLink: (path: string) => void;
  /** Opens the Consultations sheet ("Book a consultation"). */
  onBook?: () => void;
  /** The expert can correct a twin answer in a real chat (X08). */
  onCorrect?: (message: Message, question: string) => void;
}) {
  const twinSender = { name: expertName };
  const userSide = viewer === "user" ? "me" : "them";
  const twinSide = viewer === "user" ? "them" : "me";
  const items: ReactNode[] = [];

  for (const [index, m] of thread.messages.entries()) {
    // Booking a consultation (a system sender with a text or slots kind): the app writes these
    // fixed messages, but in the chat they are the expert's, signed like the twin (Martin, 2026-12-11).
    if (m.sender === "system" && m.kind !== "system") {
      const meetId = typeof m.meta.consultation_id === "string" ? m.meta.consultation_id : null;
      items.push(
        <ChatBubble
          key={m.id}
          from={twinSide}
          variant={viewer === "user" ? "expert-ai" : "twin"}
          sender={twinSender}
          thinking={m.status === "pending"}
          time={m.status === "pending" ? undefined : formatBubbleTime(m.created_at)}
          footer={
            m.kind === "slots" ? (
              <SlotsFooter chatId={chatId} message={m} readOnly={viewer !== "user"} />
            ) : m.meta.event === "meet" && meetId ? (
              <MeetFooter chatId={chatId} consultationId={meetId} />
            ) : undefined
          }
        >
          {/* Old text ones may carry a link; the new Meet message carries no URL (D41). */}
          {m.kind === "slots" ? <PlainText text={m.body} /> : <ChatMarkdown text={m.body} onInternalLink={onInternalLink} />}
        </ChatBubble>,
      );
      continue;
    }
    if (m.sender === "system" || m.kind === "system") {
      // The booked line is written in the user's zone: the expert reads it in theirs.
      const body = (viewer === "expert" && bookedText(m.meta, deviceZone())) || m.body;
      items.push(<SystemMessage key={m.id}>{body}</SystemMessage>);
      continue;
    }
    const time = m.status === "pending" ? undefined : formatBubbleTime(m.created_at);
    if (m.sender === "user") {
      // Ticks are the sender's: the user's bubbles carry none on the expert's screen.
      items.push(
        <ChatBubble key={m.id} from={userSide} time={time} ticks={viewer === "user" ? tickStatus(m.ticks) : undefined}>
          <PlainText text={m.body} />
        </ChatBubble>,
      );
    } else if (m.sender === "twin") {
      // The "Book a consultation" button is for the user: the expert doesn't get it.
      const offer = viewer === "user" && m.meta.offer_one_to_one === true;
      const question = thread.messages
        .slice(0, index)
        .reverse()
        .find((item) => item.sender === "user" && item.kind === "text")?.body;
      const menu = viewer === "expert" && onCorrect && question ? (
        <Menu
          label="Twin message options"
          items={[{
            id: "correct",
            label: "Correct",
            icon: <PencilIcon size={18} />,
            onSelect: () => onCorrect(m, question),
          }]}
        />
      ) : undefined;
      items.push(
        <ChatBubble
          key={m.id}
          from={twinSide}
          ticks={tickStatus(m.ticks)}
          variant={viewer === "user" ? "expert-ai" : "twin"}
          sender={twinSender}
          menu={menu}
          thinking={m.status === "pending"}
          time={time}
          footer={
            m.kind === "slots" ? (
              <SlotsFooter chatId={chatId} message={m} readOnly={viewer !== "user"} />
            ) : offer ? (
              <Button variant="secondary" size="compact" disabled={!onBook} onClick={onBook}>
                Book a consultation
              </Button>
            ) : undefined
          }
        >
          {m.kind === "slots" ? <PlainText text={m.body} /> : <ChatMarkdown text={m.body} onInternalLink={onInternalLink} />}
        </ChatBubble>,
      );
    } else if (viewer === "user") {
      items.push(
        <ChatBubble key={m.id} from="them" variant="expert-human" sender={twinSender} time={time}>
          <PlainText text={m.body} />
        </ChatBubble>,
      );
    } else {
      // The expert's own message, on its side, without a name or an AI tag.
      items.push(
        <ChatBubble key={m.id} from="me" time={time} ticks={tickStatus(m.ticks)}>
          <PlainText text={m.body} />
        </ChatBubble>,
      );
    }
  }

  // The user just arrived: the spinner is there before the server has even answered.
  if (thread.arriving && !hasPendingTwin(thread.messages)) {
    items.push(
      <ChatBubble
        key="arriving"
        from="them"
        variant={viewer === "user" ? "expert-ai" : "twin"}
        sender={twinSender}
        thinking
      />,
    );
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
