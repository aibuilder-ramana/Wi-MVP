"use client";
// The menu's row for the website chat: its name (from the first message, or
// the user's own), and the pencil to rename it. "Chat with Wi" until the first
// message makes the chat. WhatsApp is a separate conversation.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState, type FormEvent } from "react";
import { MessageCircleIcon, PencilIcon, cn } from "@/components/ui";
import { renameConversation } from "@/lib/api/wi";
import { useChatStore } from "./ChatStore";

export function WebChatRow({ onNavigate }: { onNavigate?: () => void }) {
  const { webChat, refreshWebChat } = useChatStore();
  const pathname = usePathname();
  const active = (pathname.replace(/\/$/, "") || "/") === "/";
  const title = webChat?.title || "Chat with Wi";
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(title);
  const [saving, setSaving] = useState(false);

  const start = () => {
    setName(title);
    setEditing(true);
  };

  const save = async (event?: FormEvent) => {
    event?.preventDefault();
    const next = name.trim();
    if (!webChat || !next || next === webChat.title) {
      setEditing(false);
      return;
    }
    setSaving(true);
    try {
      await renameConversation(webChat.id, next);
      refreshWebChat();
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
          <label htmlFor="rename-web-chat" className="sr-only">
            Chat name
          </label>
          <input
            id="rename-web-chat"
            autoFocus
            value={name}
            maxLength={120}
            disabled={saving}
            onChange={(e) => setName(e.target.value)}
            onBlur={() => void save()}
            onKeyDown={(e) => {
              if (e.key === "Escape") setEditing(false);
            }}
            className="field-text min-w-0 flex-1 border-0 bg-transparent text-ink outline-none"
          />
        </form>
      </li>
    );
  }

  return (
    <li className="group relative">
      <Link
        href="/"
        onClick={onNavigate}
        aria-current={active ? "page" : undefined}
        title={title}
        className={cn(
          "caption flex h-10 items-center gap-2.5 rounded-md px-2 no-underline lg:h-8",
          webChat && "pr-8",
          active ? "bg-tint-selected font-medium text-ink" : "text-text-secondary hover:bg-surface-sunk hover:text-ink",
        )}
      >
        <MessageCircleIcon size={16} />
        <span className="min-w-0 flex-1 truncate">{title}</span>
      </Link>
      {webChat && (
        <button
          type="button"
          aria-label={`Rename “${title}”`}
          title="Rename"
          onClick={start}
          className="absolute right-1 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-text-muted opacity-100 hover:bg-surface-card hover:text-ink lg:size-6 lg:opacity-0 lg:group-hover:opacity-100 lg:focus-visible:opacity-100"
        >
          <PencilIcon size={13} />
        </button>
      )}
    </li>
  );
}
