"use client";
// `/chat?c=wi`: the chat with the Wi agent (E19). The same conversation the user has with Wi on WhatsApp, drawn
// with our UI: Wi's Markdown, its reply buttons (only the last group can be tapped) and its cards, and links to this
// app that stay in the app. What is written here is answered here: nothing goes out on WhatsApp.
// Like ChatView, it is not inside AppShell: it does the sign-in redirect and the tab's stream itself.
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import {
  Button,
  Callout,
  ChatBubble,
  ChatHeader,
  ChatMarkdown,
  ChatScreen,
  Composer,
  InfoCard,
  MessageList,
  NewMessagesButton,
  Spinner,
  SystemMessage,
} from "@/components/ui";
import { refreshSession } from "@/lib/chats/session";
import { closeChat, loadOlderWiMessages, openWiChat, retryWi, sendWi, useTyping, useWiThread, WI_CHAT_ID } from "@/lib/chats/store";
import { formatBubbleTime } from "@/lib/chats/format";
import { useChatEvents } from "@/lib/chats/use-events";
import { useThreadScroll } from "@/lib/chats/use-thread-scroll";
import type { WiCard, WiMessage } from "@/lib/chats/types";
import { useRequireSession } from "./AppShell";
import { LiveConnection } from "./LiveConnection";
import { openInternalLink } from "./open-link";

/** Where "Connect Google" goes: the web service's disclosure page, then Google's consent (the session cookie is enough). */
const CONNECT_GOOGLE_PATH = "/connect/google";

function Centered({ children }: { children: React.ReactNode }) {
  return <div className="flex flex-1 flex-col items-center justify-center gap-4 p-5">{children}</div>;
}

function PlainText({ text }: { text: string }) {
  return <span className="min-w-0 break-words whitespace-pre-wrap">{text}</span>;
}

/** The time in a bubble: only when it is exact (Wi's replies carry the time of the question they answer). */
function bubbleTime(m: WiMessage): string | undefined {
  return m.at && m.at_exact ? formatBubbleTime(m.at) : undefined;
}

/** The last group of Wi's buttons, while nothing was asked after it: the only one that can be tapped (like WhatsApp). */
function activeButtonsId(messages: WiMessage[]): string | null {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const m = messages[i];
    if (m.role === "user") return null;
    if (m.buttons.length > 0) return m.id;
  }
  return null;
}

function Card({ card }: { card: WiCard }) {
  if (card.action !== "connect_google") return null;
  return (
    // A backend page (outside this app's base path), so a full navigation, not the router.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    <Button size="compact" onClick={() => window.location.assign(CONNECT_GOOGLE_PATH)}>
      {card.title}
    </Button>
  );
}

/** Under Wi's text: its reply buttons and its cards. */
function wiFooter(message: WiMessage, active: boolean) {
  const cards = message.cards.filter((card) => card.action === "connect_google");
  if (message.buttons.length === 0 && cards.length === 0) return undefined;
  return (
    <div className="flex flex-col gap-2 self-stretch pt-1">
      {message.buttons.map((button) => (
        <Button
          key={button.id}
          variant="secondary"
          size="compact"
          disabled={!active}
          onClick={() => sendWi({ button_id: button.id, button_title: button.title })}
        >
          {button.title}
        </Button>
      ))}
      {cards.map((card) => (
        <Card key={`${card.action}:${card.title}`} card={card} />
      ))}
    </div>
  );
}

function failedText(m: WiMessage): string {
  return m.error === "agent_busy" ? "Wi was busy with another message. Tap to try again" : "Not sent. Tap to retry";
}

function WiThreadView() {
  const router = useRouter();
  const wi = useWiThread();
  const typing = useTyping(WI_CHAT_ID);
  const { messages } = wi;
  const last = messages[messages.length - 1];
  const working = messages.some((m) => m.role === "user" && m.status === "pending");
  const activeId = working ? null : activeButtonsId(messages);

  const { scrollRef, onScroll, hasNew, scrollToBottom } = useThreadScroll({
    ready: true,
    lastKey: last ? `${last.id}:${last.status}` : null,
    lastIsMine: last?.role === "user",
    firstKey: -wi.olderCount,
    hasOlder: wi.hasMore,
    onNearTop: () => void loadOlderWiMessages(),
  });

  const back = () => router.push("/chats");
  const typingNow = working || typing?.who === "wi";

  return (
    <ChatScreen
      header={<ChatHeader variant="wi" name="Wi" typing={typingNow} onBack={back} />}
      banner={<LiveConnection />}
      composer={<Composer placeholder="Message" onSend={(text) => sendWi({ text })} />}
    >
      <MessageList
        scrollRef={scrollRef}
        onScroll={onScroll}
        label="Chat with Wi"
        top={
          wi.hasMore ? (
            <div className="flex h-6 shrink-0 items-center justify-center text-text-muted">
              {wi.loadingOlder && <Spinner size={16} />}
            </div>
          ) : wi.olderSummarized ? (
            <SystemMessage>Older messages were summarized.</SystemMessage>
          ) : undefined
        }
        floating={hasNew ? <NewMessagesButton onClick={scrollToBottom} /> : undefined}
      >
        {messages.length === 0 && <SystemMessage>Ask Wi anything.</SystemMessage>}
        {messages.map((m) =>
          m.role === "user" ? (
            <ChatBubble
              key={m.id}
              from="me"
              time={bubbleTime(m)}
              ticks={m.status === "pending" ? "sending" : undefined}
              error={m.status === "failed" ? failedText(m) : undefined}
              onClick={m.status === "failed" ? () => retryWi(m) : undefined}
            >
              <PlainText text={m.text_md} />
            </ChatBubble>
          ) : (
            <ChatBubble key={m.id} from="them" variant="wi" time={bubbleTime(m)} footer={wiFooter(m, m.id === activeId)}>
              <ChatMarkdown text={m.text_md} onInternalLink={(path) => openInternalLink(router, path)} />
            </ChatBubble>
          ),
        )}
        {typingNow && <ChatBubble key="wi-typing" from="them" variant="wi" thinking />}
      </MessageList>
    </ChatScreen>
  );
}

export function WiChat() {
  const router = useRouter();
  const session = useRequireSession();
  useChatEvents(session.status === "ready");
  const wi = useWiThread();
  const back = () => router.push("/chats");
  const header = <ChatHeader variant="wi" name="Wi" onBack={back} />;

  useEffect(() => {
    void openWiChat();
    return () => closeChat(WI_CHAT_ID);
  }, []);

  if (session.status === "unavailable") {
    return (
      <ChatScreen header={header}>
        <Centered>
          <Callout variant="consent">Chats aren&apos;t available yet.</Callout>
        </Centered>
      </ChatScreen>
    );
  }
  if (wi.status === "disabled") {
    return (
      <ChatScreen header={header}>
        <Centered>
          <InfoCard title="Wi">Soon you&apos;ll be able to talk to Wi here too.</InfoCard>
          <Button onClick={back}>Back to chats</Button>
        </Centered>
      </ChatScreen>
    );
  }
  if (wi.status === "ready") return <WiThreadView />;
  if (wi.status === "error" || session.status === "error") {
    return (
      <ChatScreen header={header} banner={<LiveConnection />}>
        <Centered>
          <Callout variant="consent">{session.status === "error" ? session.error : "We couldn't load this chat."}</Callout>
          <Button
            onClick={() => {
              if (session.status === "error") void refreshSession();
              void openWiChat();
            }}
          >
            Try again
          </Button>
        </Centered>
      </ChatScreen>
    );
  }
  return (
    <ChatScreen header={header} banner={<LiveConnection />}>
      <Centered>
        <Spinner size={24} className="text-brand-blue" />
      </Centered>
    </ChatScreen>
  );
}
