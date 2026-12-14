"use client";
// The menu's Problems: the user's web chats, one per problem, newest activity
// first, each with its status glyph; solved ones fold into "Solved". Search
// filters them by name; the pencil renames one (Wi never renames it after).
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { PencilIcon, cn } from "@/components/ui";
import { renameConversation, type WebChat } from "@/lib/api/wi";
import { useChatStore } from "./ChatStore";

const GLYPH: Record<WebChat["status"], string> = {
  understood: "g-new",
  plan: "g-prog",
  in_progress: "g-prog",
  solved: "g-done",
};

const STATE: Record<WebChat["status"], string> = {
  understood: "Understood",
  plan: "Plan ready",
  in_progress: "In progress",
  solved: "Solved",
};

export const chatHref = (id: string) => `/?c=${encodeURIComponent(id)}`;

/** "9:12", "Mon", "28 Jul": how long ago a chat last moved, as in the mockup. */
function when(iso: string): string {
  const at = new Date(iso);
  const now = new Date();
  const days = (now.getTime() - at.getTime()) / 86_400_000;
  if (days < 1 && at.getDate() === now.getDate()) return at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (days < 7) return at.toLocaleDateString([], { weekday: "short" });
  return at.toLocaleDateString([], { day: "numeric", month: "short" });
}

export function ProblemsList({ query, onNavigate }: { query: string; onNavigate?: () => void }) {
  return (
    <Suspense fallback={null}>
      <Problems query={query} onNavigate={onNavigate} />
    </Suspense>
  );
}

function Problems({ query, onNavigate }: { query: string; onNavigate?: () => void }) {
  const { chats } = useChatStore();
  const active = useSearchParams().get("c");
  const [showSolved, setShowSolved] = useState(false);
  const q = query.trim().toLowerCase();
  const shown = q ? chats.filter((c) => c.title.toLowerCase().includes(q)) : chats;
  const open = shown.filter((c) => c.status !== "solved");
  const solved = shown.filter((c) => c.status === "solved");

  return (
    <section aria-label="Problems" className="flex min-h-0 flex-col gap-px">
      <h2 className="m-0 px-2 pb-1.5 text-xs font-medium text-text-muted">Problems</h2>
      {chats.length === 0 ? (
        <p className="m-0 px-2 py-0.5 text-[13px] leading-[18px] text-text-muted">Nothing yet. Explain a problem and Wi gets to work.</p>
      ) : shown.length === 0 ? (
        <p className="m-0 px-2 py-0.5 text-[13px] leading-[18px] text-text-muted">No chat matches “{query.trim()}”.</p>
      ) : (
        <ul className="m-0 flex list-none flex-col gap-px p-0">
          {open.map((c) => (
            <Row key={c.id} chat={c} active={c.id === active} onNavigate={onNavigate} />
          ))}
          {solved.length > 0 && (
            <li>
              <button
                type="button"
                aria-expanded={showSolved || !!q}
                onClick={() => setShowSolved((s) => !s)}
                className="flex h-10 w-full items-center gap-2.5 rounded-md px-2 text-left text-sm text-text-muted hover:bg-surface-sunk lg:h-8"
              >
                <span className="g g-done" aria-hidden="true" />
                <span className="flex-1">Solved</span>
                <span className="text-xs">{solved.length}</span>
              </button>
            </li>
          )}
          {(showSolved || q) && solved.map((c) => <Row key={c.id} chat={c} active={c.id === active} onNavigate={onNavigate} />)}
        </ul>
      )}
    </section>
  );
}

function Row({ chat, active, onNavigate }: { chat: WebChat; active: boolean; onNavigate?: () => void }) {
  const { refreshChats } = useChatStore();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(chat.title);
  const [saving, setSaving] = useState(false);

  const save = async (event?: FormEvent) => {
    event?.preventDefault();
    const title = name.trim();
    if (!title || title === chat.title) {
      setEditing(false);
      setName(chat.title);
      return;
    }
    setSaving(true);
    try {
      await renameConversation(chat.id, title);
      refreshChats();
      setEditing(false);
    } catch {
      setName(chat.title);
      setEditing(false);
    } finally {
      setSaving(false);
    }
  };

  if (editing) {
    return (
      <li>
        <form onSubmit={save} className="flex h-10 items-center gap-2 rounded-md bg-surface-card px-2 shadow-[inset_0_0_0_1px_var(--border-control)] lg:h-8">
          <span className={cn("g", GLYPH[chat.status])} aria-hidden="true" />
          <label htmlFor={`rename-${chat.id}`} className="sr-only">
            Chat name
          </label>
          <input
            id={`rename-${chat.id}`}
            autoFocus
            value={name}
            maxLength={120}
            disabled={saving}
            onChange={(e) => setName(e.target.value)}
            onBlur={() => void save()}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                setName(chat.title);
                setEditing(false);
              }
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
        title={`${chat.title} · ${STATE[chat.status]}`}
        className={cn(
          "flex h-10 items-center gap-2.5 rounded-md px-2 pr-8 text-sm no-underline lg:h-8",
          active ? "bg-tint-selected font-medium text-ink" : "text-text-secondary hover:bg-surface-sunk hover:text-ink",
        )}
      >
        <span className={cn("g", GLYPH[chat.status])} role="img" aria-label={STATE[chat.status]} />
        <span className="min-w-0 flex-1 truncate">{chat.title}</span>
        <span className="text-xs text-text-muted group-hover:invisible">{when(chat.last_message_at)}</span>
      </Link>
      <button
        type="button"
        aria-label={`Rename “${chat.title}”`}
        title="Rename"
        onClick={() => setEditing(true)}
        className="absolute right-1 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-md text-text-muted opacity-100 hover:bg-surface-card hover:text-ink lg:size-6 lg:opacity-0 lg:group-hover:opacity-100 lg:focus-visible:opacity-100"
      >
        <PencilIcon size={13} />
      </button>
    </li>
  );
}
