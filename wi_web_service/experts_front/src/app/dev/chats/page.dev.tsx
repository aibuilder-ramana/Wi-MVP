"use client";

// Development-only debug page of the chats store (E12): the raw state, live, plus a few
// buttons to drive it (load the list, open a chat, send, read, typing, retry).
// `page.dev.tsx`: the route only exists with `npm run dev` (next.config.ts), never in the
// static export. Open http://localhost:3100/experts/dev/chats
import { useState, type ReactNode } from "react";
import { AppShell } from "@/components/app/AppShell";
import { Button } from "@/components/ui";
import {
  closeChat,
  loadChatList,
  loadOlderMessages,
  markChatRead,
  notifyTyping,
  openChat,
  retryChatMessage,
  sendChatMessage,
  stopTyping,
  useChatList,
  useChats,
  useChatThread,
  useConnection,
  useTyping,
} from "@/lib/chats/store";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="type-overline m-0 text-text-muted uppercase">{title}</h2>
      {children}
    </section>
  );
}

function Raw({ value, testId }: { value: unknown; testId?: string }) {
  return (
    <pre
      data-testid={testId}
      className="caption m-0 max-h-96 overflow-auto rounded-sm border border-border-subtle bg-surface-subtle p-2 whitespace-pre-wrap break-all"
    >
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

function OpenChat({ chatId }: { chatId: string }) {
  const thread = useChatThread(chatId);
  const typing = useTyping(chatId);
  const [text, setText] = useState("");

  const send = () => {
    const body = text.trim();
    if (!body) return;
    stopTyping(chatId);
    sendChatMessage(chatId, body);
    setText("");
  };

  return (
    <Section title={`Chat ${chatId.slice(0, 8)}`}>
      <p className="caption m-0 text-text-secondary" data-testid="typing">
        typing: {typing ? `${typing.who} (until ${new Date(typing.until).toLocaleTimeString()})` : "—"}
      </p>
      <ol className="m-0 flex list-none flex-col gap-1 p-0" data-testid="messages">
        {thread?.messages.map((m) => (
          <li key={m.id} className="caption text-ink">
            #{m.seq} · {m.sender}
            {m.mine ? " (mine)" : ""} · {m.status} · ticks: {m.ticks ?? "—"} · {m.body || "…"}
          </li>
        ))}
        {thread?.outbox.map((o) => (
          <li key={o.client_id} className="caption text-text-muted">
            outbox · {o.status}
            {o.queued ? " (queued)" : ""} · {o.body}{" "}
            {o.status === "failed" && (
              <button type="button" className="link-text text-brand-blue" onClick={() => retryChatMessage(chatId, o.client_id)}>
                Tap to retry
              </button>
            )}
          </li>
        ))}
      </ol>
      <textarea
        aria-label="Message"
        className="body min-h-touch rounded-sm border border-border-control bg-surface-card p-2 text-ink"
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          if (e.target.value.trim()) notifyTyping(chatId);
          else stopTyping(chatId);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            send();
          }
        }}
      />
      <div className="flex flex-wrap gap-2">
        <Button size="compact" onClick={send}>
          Send
        </Button>
        <Button size="compact" variant="secondary" onClick={() => void markChatRead(chatId)}>
          Mark read
        </Button>
        <Button size="compact" variant="secondary" onClick={() => void loadOlderMessages(chatId)}>
          Load older
        </Button>
        <Button size="compact" variant="secondary" onClick={() => closeChat(chatId)}>
          Close
        </Button>
      </div>
    </Section>
  );
}

export default function ChatsDebug() {
  const connection = useConnection();
  const list = useChatList();
  const openChatId = useChats((s) => s.openChatId);
  const state = useChats((s) => s);

  return (
    <AppShell title="Chats debug">
      <Section title="Connection">
        <p className="body m-0 text-ink" data-testid="connection">
          {connection.status}
          {connection.stopReason ? ` (${connection.stopReason})` : ""} · attempts {connection.attempts}
        </p>
      </Section>
      <Section title="List">
        <Button size="compact" variant="secondary" onClick={() => void loadChatList()}>
          Load list
        </Button>
        <ul className="m-0 flex list-none flex-col gap-1 p-0" data-testid="list">
          {list?.map((row) => (
            <li key={row.id} className="caption flex items-center gap-2 text-ink">
              <span className="flex-1">
                {row.title} · {row.role} · unread {row.unread} · {row.last_message?.preview ?? "—"} · ticks{" "}
                {row.last_message?.ticks ?? "—"}
                {row.pinned_at ? " · pinned" : ""}
              </span>
              {row.kind === "expert" && (
                <button type="button" className="link-text text-brand-blue" onClick={() => void openChat(row.id)}>
                  Open
                </button>
              )}
            </li>
          ))}
        </ul>
      </Section>
      {openChatId && <OpenChat chatId={openChatId} />}
      <Section title="Raw store">
        <Raw value={state} testId="raw" />
      </Section>
    </AppShell>
  );
}
