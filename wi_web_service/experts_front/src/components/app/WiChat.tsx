"use client";
// `/chat?c=wi`: the user's conversation with Wi (D35, D39), the same conversation as on WhatsApp and in the Wi app
// at the site root. It is read once when the screen opens; the user writes here and Wi's answer comes back in the
// same request (it can take a while: a thinking bubble shows meanwhile). Wi's buttons send their id back, like a
// tap on WhatsApp. Nothing written here goes out on WhatsApp. Text only for now (no photos or audio).
// States: loading, empty (no messages yet: write the first one), no WhatsApp number (409: no conversation, the box
// is off), error.
import { CreditLine } from "@/components/Credits";
import { useRouter } from "next/navigation";
import { useCallback, useContext, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import {
  Button,
  Callout,
  ChatBubble,
  ChatHeader,
  ChatMarkdown,
  ChatScreen,
  Composer,
  MessageList,
  Spinner,
  SystemMessage,
  ChatPane,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { sendToWi, type WiButton, type WiHistoryMessage } from "@/lib/api/wi";
import { formatBubbleTime } from "@/lib/chats/format";
import { useWiHistory } from "@/lib/chats/wi-history";
import { useSession } from "@/lib/chats/session";
import { openInternalLink } from "./open-link";

const NOT_ANSWERED = "Wi couldn't answer just now. Please try again in a moment.";
const NO_WHATSAPP = "Wi talks with you through your WhatsApp number, and this account has none.";

type Line = {
  credits?: import("@/components/Credits").Receipt;
  key: number;
  role: "user" | "wi" | "error";
  text: string;
  at: string | null;
  buttons?: WiButton[];
  /** A button of this message was tapped: its buttons are gone. */
  used?: boolean;
};

let lastKey = 0;
const nextKey = () => ++lastKey;

function Centered({ children }: { children: ReactNode }) {
  return <div className="flex flex-1 flex-col items-center justify-center gap-4 p-5 text-center">{children}</div>;
}

export function WiChat() {
  const router = useRouter();
  const session = useSession();
  const { history, reload } = useWiHistory(session.status === "ready");
  const pane = useContext(ChatPane);
  const header = <ChatHeader variant="wi" name="Wi" onBack={() => (pane ? pane.close() : router.push("/chats"))} />;

  if (session.status === "ready" && (history.status === "ready" || history.status === "empty")) {
    const initial = history.status === "ready" ? history.messages : [];
    return <WiConversation header={header} initial={initial} />;
  }

  let body: ReactNode;
  if (session.status === "error") {
    body = <Callout variant="consent">{session.error}</Callout>;
  } else if (history.status === "no_whatsapp") {
    body = <p className="body m-0 text-text-secondary">{NO_WHATSAPP}</p>;
  } else if (history.status === "error") {
    body = (
      <>
        <Callout variant="consent">Couldn&apos;t load your chat with Wi.</Callout>
        <Button variant="secondary" onClick={reload}>
          Try again
        </Button>
      </>
    );
  } else {
    body = <Spinner size={24} className="text-brand-blue" />;
  }
  return (
    <ChatScreen
      header={header}
      composer={
        <Composer
          onSend={() => undefined}
          placeholder="Message Wi"
          disabled
          notice={history.status === "no_whatsapp" ? NO_WHATSAPP : undefined}
        />
      }
    >
      <Centered>{body}</Centered>
    </ChatScreen>
  );
}

/** The conversation once the history is in: it starts from it and grows with what is sent here. */
function WiConversation({ header, initial }: { header: ReactNode; initial: WiHistoryMessage[] }) {
  const router = useRouter();
  const [lines, setLines] = useState<Line[]>(() =>
    initial.map((m) => ({ key: nextKey(), role: m.role, text: m.text, credits: m.credits, at: m.at })),
  );
  const [sending, setSending] = useState(false);
  const sendingRef = useRef(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Opens at the newest message, and follows the conversation as it grows.
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [lines, sending]);

  const send = useCallback(async (text: string, shown: string = text) => {
    if (sendingRef.current || !text.trim()) return;
    sendingRef.current = true;
    setSending(true);
    setLines((l) => [...l, { key: nextKey(), role: "user", text: shown, at: new Date().toISOString() }]);
    try {
      const reply = await sendToWi(text);
      const at = new Date().toISOString();
      setLines((l) => [...l, ...reply.map((r) => ({ key: nextKey(), role: "wi" as const, text: r.text, at, credits: r.credits, buttons: r.buttons }))]);
    } catch (error) {
      if (error instanceof ApiError && (error.code === "credits_exhausted" || error.code === "credits_unavailable" || error.code === "task_limit" || error.code === "daily_budget")) {
        setLines((l) => l.slice(0, -1));
        return false;
      }
      const message = error instanceof ApiError && error.status !== 409 ? error.message : NOT_ANSWERED;
      setLines((l) => [...l, { key: nextKey(), role: "error", text: message || NOT_ANSWERED, at: null }]);
    } finally {
      sendingRef.current = false;
      setSending(false);
    }
  }, []);

  const tap = (line: Line, button: WiButton) => {
    if (sendingRef.current) return;
    setLines((l) => l.map((x) => (x.key === line.key ? { ...x, used: true } : x)));
    void send(button.id, button.title);
  };

  const empty = lines.length === 0 && !sending;
  return (
    <ChatScreen
      header={header}
      composer={<Composer onSend={(text) => send(text)} placeholder="Message Wi" disabled={sending} />}
    >
      {empty ? (
        <Centered>
          <p className="body m-0 text-text-secondary">Ask Wi anything. It&apos;s the same Wi as on WhatsApp.</p>
        </Centered>
      ) : (
        <MessageList scrollRef={scrollRef} label="Chat with Wi">
          {lines.map((line) => {
            const time = line.at ? formatBubbleTime(line.at) : undefined;
            if (line.role === "error") return <SystemMessage key={line.key}>{line.text}</SystemMessage>;
            if (line.role === "user") {
              return (
                <ChatBubble key={line.key} from="me" time={time}>
                  <span className="min-w-0 break-words whitespace-pre-wrap">{line.text}</span>
                  <CreditLine receipt={line.credits} />
              </ChatBubble>
              );
            }
            const buttons = !line.used && line.buttons?.length ? line.buttons : null;
            return (
              <ChatBubble
                key={line.key}
                from="them"
                variant="wi"
                time={time}
                footer={
                  buttons ? (
                    <div className="flex flex-wrap gap-2">
                      {buttons.map((b) => (
                        <Button key={b.id} variant="secondary" size="compact" disabled={sending} onClick={() => tap(line, b)}>
                          {b.title}
                        </Button>
                      ))}
                    </div>
                  ) : undefined
                }
              >
                <ChatMarkdown text={line.text} onInternalLink={(path) => openInternalLink(router, path)} />
              </ChatBubble>
            );
          })}
          {sending && <ChatBubble from="them" variant="wi" thinking />}
        </MessageList>
      )}
    </ChatScreen>
  );
}
