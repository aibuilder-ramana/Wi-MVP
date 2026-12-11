"use client";
// `/chat?c=wi`: the user's conversation with Wi, read-only (D35). The conversation belongs to the Wi app at the
// site root (wi_front), the same one as on WhatsApp; here it is read once when the screen opens, with no text box,
// and "Continue with Wi" goes there. States: loading, empty (no messages yet, or no WhatsApp number: 409), error.
import { useRouter } from "next/navigation";
import { useLayoutEffect, useRef, type ReactNode } from "react";
import {
  Button,
  Callout,
  ChatBubble,
  ChatHeader,
  ChatMarkdown,
  ChatScreen,
  MessageList,
  ReadOnlyFooter,
  Spinner,
} from "@/components/ui";
import { formatBubbleTime } from "@/lib/chats/format";
import { WI_APP_PATH, useWiHistory } from "@/lib/chats/wi-history";
import { useRequireSession } from "./AppShell";
import { openInternalLink } from "./open-link";

function Centered({ children }: { children: ReactNode }) {
  return <div className="flex flex-1 flex-col items-center justify-center gap-4 p-5 text-center">{children}</div>;
}

export function WiChat() {
  const router = useRouter();
  const session = useRequireSession();
  const { history, reload } = useWiHistory(session.status === "ready");
  const scrollRef = useRef<HTMLDivElement>(null);

  // Opens at the newest message, like any chat.
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (history.status === "ready" && el) el.scrollTop = el.scrollHeight;
  }, [history]);

  let body: ReactNode;
  if (session.status === "error") {
    body = (
      <Centered>
        <Callout variant="consent">{session.error}</Callout>
      </Centered>
    );
  } else if (history.status === "ready") {
    body = (
      <MessageList scrollRef={scrollRef} label="Chat with Wi">
        {history.messages.map((m, i) => {
          const time = m.at ? formatBubbleTime(m.at) : undefined;
          return m.role === "user" ? (
            <ChatBubble key={i} from="me" time={time}>
              <span className="min-w-0 break-words whitespace-pre-wrap">{m.text}</span>
            </ChatBubble>
          ) : (
            <ChatBubble key={i} from="them" variant="wi" time={time}>
              <ChatMarkdown text={m.text} onInternalLink={(path) => openInternalLink(router, path)} />
            </ChatBubble>
          );
        })}
      </MessageList>
    );
  } else if (history.status === "empty") {
    body = (
      <Centered>
        <p className="body m-0 text-text-secondary">Your conversation with Wi will show here.</p>
      </Centered>
    );
  } else if (history.status === "error") {
    body = (
      <Centered>
        <Callout variant="consent">Couldn&apos;t load your chat with Wi.</Callout>
        <Button variant="secondary" onClick={reload}>
          Try again
        </Button>
      </Centered>
    );
  } else {
    body = (
      <Centered>
        <Spinner size={24} className="text-brand-blue" />
      </Centered>
    );
  }

  return (
    <ChatScreen
      header={<ChatHeader variant="wi" name="Wi" onBack={() => router.push("/chats")} />}
      composer={
        <ReadOnlyFooter note="Read-only here. Keep talking to Wi in the Wi app.">
          <Button href={WI_APP_PATH} external>
            Continue with Wi
          </Button>
        </ReadOnlyFooter>
      }
    >
      {body}
    </ChatScreen>
  );
}
