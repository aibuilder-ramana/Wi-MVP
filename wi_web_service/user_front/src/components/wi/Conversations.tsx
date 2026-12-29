"use client";
// The menu's conversations with Wi on the website: one per topic, newest
// activity first (owner, 2026-12-29: past conversations must be visible, and a
// new topic gets its own). New conversation opens an empty chat; the pencil
// renames one (Wi never renames it after). WhatsApp is a separate conversation.
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { MessageCircleIcon, PencilIcon, PlusIcon, cn } from "@/components/ui";
import { renameConversation, type WebChat } from "@/lib/api/wi";
import { useChatStore } from "./ChatStore";

/** A web chat's address: client navigation between chats, no reload. */
export const chatHref = (id: string) => `/?c=${encodeURIComponent(id)}`;
/** An empty chat: the first message starts a new conversation. */
export const NEW_CHAT = "new";
export const NEW_CHAT_HREF = `/?c=${NEW_CHAT}`;

/** "9:12", "Mon", "28 Jul": when a chat last moved. */
function when(iso: string): string {
  const at = new Date(iso);
  const now = new Date();
  const days = (now.getTime() - at.getTime()) / 86_400_000;
  if (days < 1 && at.getDate() === now.getDate()) return at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (days < 7) return at.toLocaleDateString([], { weekday: "short" });
  return at.toLocaleDateString([], { day: "numeric", month: "short" });
}

export function Conversations({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <Suspense fallback={null}>
      <List onNavigate={onNavigate} />
    </Suspense>
  );
}

function List({ onNavigate }: { onNavigate?: () => void }) {
  const { chats } = useChatStore();
  const pathname = usePathname();
  const onChat = (pathname.replace(/\/$/, "") || "/") === "/";
  const param = useSearchParams().get("c");
  // "/" shows the latest chat; "/?c=new" none yet.
  const active = !onChat ? null : param === NEW_CHAT ? null : param ?? chats[0]?.id ?? null;

  return (
    <>
      <Link
        href={NEW_CHAT_HREF}
        onClick={onNavigate}
        className="flex h-10 items-center gap-2 rounded-md border border-border-control bg-surface-card px-3 text-sm font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink lg:h-9"
      >
        <PlusIcon size={15} /> New conversation
      </Link>
      {chats.length > 0 && (
        <section aria-label="Conversations" className="flex min-h-0 flex-col gap-px">
          <h2 className="m-0 px-2 pb-1.5 text-xs font-medium text-text-muted">Conversations</h2>
          <ul className="m-0 flex list-none flex-col gap-px p-0">
            {chats.map((c) => (
              <Row key={c.id} chat={c} active={c.id === active} onNavigate={onNavigate} />
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function Row({ chat, active, onNavigate }: { chat: WebChat; active: boolean; onNavigate?: () => void }) {
  const { refreshChats } = useChatStore();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(chat.title);
  const [saving, setSaving] = useState(false);

  const save = async (event?: FormEvent) => {
    event?.preventDefault();
    const next = name.trim();
    if (!next || next === chat.title) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      await renameConversation(chat.id, next);
      refreshChats();
    } finally {
      setSaving(false);
      setEditing(false);
    }
  };

  if (editing) {
    return (
      <li>
        <form onSubmit={save} className="flex h-10 items-center gap-2.5 rounded-md bg-surface-card px-2 shadow-[inset_0_0_0_1px_var(--border-control)] lg:h-8">
          <MessageCircleIcon size={16} />
          <label htmlFor={`rename-${chat.id}`} className="sr-only">Conversation name</label>
          <input
            id={`rename-${chat.id}`}
            autoFocus
            value={name}
            maxLength={120}
            disabled={saving}
            onChange={(e) => setName(e.target.value)}
            onBlur={() => void save()}
            onKeyDown={(e) => {
              if (e.key === "Escape") setEditing(false);
            }}
            className="min-w-0 flex-1 border-0 bg-transparent text-sm text-ink outline-none"
          />
        </form>
      </li>
    );
  }

  return (
    <li className="group relative">
      <Link
        href={chatHref(chat.id)}
        onClick={onNavigate}
        aria-current={active ? "page" : undefined}
        title={chat.title}
        className={cn(
          "flex h-10 items-center gap-2.5 rounded-md px-2 pr-8 text-sm no-underline lg:h-8",
          active ? "bg-tint-selected font-medium text-ink" : "text-text-secondary hover:bg-surface-sunk hover:text-ink",
        )}
      >
        <span className="min-w-0 flex-1 truncate">{chat.title}</span>
        <span className="shrink-0 text-xs font-normal text-text-muted group-hover:invisible">{when(chat.last_message_at)}</span>
      </Link>
      <button
        type="button"
        aria-label={`Rename “${chat.title}”`}
        title="Rename"
        onClick={() => {
          setName(chat.title);
          setEditing(true);
        }}
        className="absolute right-1 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-text-muted opacity-100 hover:bg-surface-card hover:text-ink lg:size-6 lg:opacity-0 lg:group-hover:opacity-100 lg:focus-visible:opacity-100"
      >
        <PencilIcon size={13} />
      </button>
    </li>
  );
}
