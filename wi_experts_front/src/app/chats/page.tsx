"use client";
// The chat list (00-producto.md §5.1, §5.2): like WhatsApp. Everything it shows comes from the
// store (src/lib/chats/store.ts); this screen only adds the selection mode (long-press / right-click),
// the multi pin and the twin on/off.
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/app/AppShell";
import {
  BotIcon,
  BotOffIcon,
  Button,
  Callout,
  ChatListHeader,
  ChatListItem,
  ChatListSkeleton,
  PinIcon,
  PinOffIcon,
  SelectionBar,
  type SelectionAction,
  type TickStatus,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { setGlobalTwin } from "@/lib/api/chats";
import { formatListTime } from "@/lib/chats/format";
import { setSessionTwin, useSession } from "@/lib/chats/session";
import {
  applyChatRows,
  loadChatList,
  pinChatRows,
  setChatTwinEnabled,
  useChatList,
  useChats,
} from "@/lib/chats/store";
import type { ChatSummary, Tick } from "@/lib/chats/types";

const TICK_STATUS: Record<Tick, TickStatus> = {
  sent: "sent",
  delivered: "delivered",
  read_ai: "read-ai",
  read_human: "read-human",
};

/** A chat where I am the expert (the only ones with a twin I can switch). */
const isMyExpertChat = (row: ChatSummary) => row.kind === "expert" && row.role === "expert" && row.twin !== null;

export default function Chats() {
  const router = useRouter();
  const session = useSession();
  const isExpert = session.status === "ready" && session.isExpert;
  const globalTwinOn = session.status === "ready" ? (session.me.twin?.enabled ?? true) : true;
  const list = useChatList();
  const listStatus = useChats((s) => s.listStatus);

  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set());
  const [allMode, setAllMode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const rows = list ?? [];
  const selectedRows = rows.filter((row) => selected.has(row.id));
  const selecting = selectedRows.length > 0;
  const myExpertRows = rows.filter(isMyExpertChat);
  // "Select all chats" is on while exactly all my expert chats are marked (and nothing else).
  const global =
    isExpert &&
    allMode &&
    selecting &&
    selectedRows.length === myExpertRows.length &&
    selectedRows.every(isMyExpertChat);

  const clearSelection = useCallback(() => {
    setSelected(new Set());
    setAllMode(false);
  }, []);

  // Back (the browser's or the phone's) and Escape leave the selection mode, like ✕.
  const pushed = useRef(false);
  useEffect(() => {
    if (!selecting) return;
    window.history.pushState(window.history.state, "");
    pushed.current = true;
    const onPop = () => {
      pushed.current = false;
      clearSelection();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") clearSelection();
    };
    window.addEventListener("popstate", onPop);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("popstate", onPop);
      window.removeEventListener("keydown", onKey);
      // Left by ✕, an action or Escape: drop the entry we added so Back doesn't need an extra tap.
      if (pushed.current) {
        pushed.current = false;
        window.history.back();
      }
    };
  }, [selecting, clearSelection]);

  function toggleRow(id: string) {
    setAllMode(false);
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAll() {
    if (global) {
      clearSelection();
      return;
    }
    setAllMode(true);
    setSelected(new Set(myExpertRows.map((row) => row.id)));
  }

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await action();
      clearSelection();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We couldn't do that. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const allPinned = selecting && selectedRows.every((row) => row.pinned_at !== null);
  const actions: SelectionAction[] = [];
  if (!global) {
    actions.push({
      id: "pin",
      label: allPinned ? "Unpin" : "Pin",
      icon: allPinned ? <PinOffIcon /> : <PinIcon />,
      onClick: () =>
        void run(async () => {
          await pinChatRows(
            selectedRows.map((row) => row.id),
            !allPinned,
          );
        }),
    });
  }
  // Twin on/off only when every marked chat is one where I am the expert.
  if (selecting && selectedRows.every(isMyExpertChat)) {
    const turnOn = global ? !globalTwinOn : !selectedRows.every((row) => row.twin?.enabled);
    actions.push({
      id: "twin",
      label: "Twin on/off",
      icon: turnOn ? <BotIcon /> : <BotOffIcon />,
      onClick: () =>
        void run(async () => {
          if (global) {
            // The global pause: also covers the chats that don't exist yet.
            const result = await setGlobalTwin(turnOn);
            setSessionTwin(result.twin);
            applyChatRows(result.chats);
          } else {
            await Promise.all(
              selectedRows.filter((row) => row.twin?.enabled !== turnOn).map((row) => setChatTwinEnabled(row.id, turnOn)),
            );
          }
        }),
    });
  }

  const header = selecting ? (
    <SelectionBar
      count={selectedRows.length}
      onClose={clearSelection}
      actions={actions}
      selectAll={isExpert && myExpertRows.length > 0 ? { checked: global, onToggle: toggleAll } : undefined}
    />
  ) : (
    <ChatListHeader />
  );

  return (
    <AppShell title="Chats" active="chats" header={header} flush>
      <ChatRows
        rows={rows}
        loaded={list !== null}
        failed={listStatus === "error"}
        selecting={selecting}
        selected={selected}
        onOpen={(id) => router.push(`/chat?c=${encodeURIComponent(id)}`)}
        onToggle={toggleRow}
        onStartSelecting={(id) => {
          setAllMode(false);
          setSelected(new Set([id]));
        }}
        error={error}
      />
    </AppShell>
  );
}

function ChatRows({
  rows,
  loaded,
  failed,
  selecting,
  selected,
  error,
  onOpen,
  onToggle,
  onStartSelecting,
}: {
  rows: ChatSummary[];
  loaded: boolean;
  failed: boolean;
  selecting: boolean;
  selected: ReadonlySet<string>;
  error: string;
  onOpen: (id: string) => void;
  onToggle: (id: string) => void;
  onStartSelecting: (id: string) => void;
}) {
  // Load (or refresh) the list each time the screen opens; the stream keeps it live after that.
  useEffect(() => {
    void loadChatList();
  }, []);

  if (!loaded) {
    return failed ? (
      <div className="flex flex-1 flex-col items-center justify-center gap-4 p-5">
        <Callout variant="consent">We couldn&apos;t load your chats.</Callout>
        <Button onClick={() => void loadChatList()}>Try again</Button>
      </div>
    ) : (
      <ChatListSkeleton />
    );
  }

  return (
    <>
      {error && (
        <div className="p-4">
          <Callout variant="consent">{error}</Callout>
        </div>
      )}
      <ul className="m-0 p-0">
        {rows.map((row) => (
          <ChatRow
            key={row.id}
            row={row}
            selecting={selecting}
            selected={selected.has(row.id)}
            onOpen={onOpen}
            onToggle={onToggle}
            onStartSelecting={onStartSelecting}
          />
        ))}
      </ul>
    </>
  );
}

function ChatRow({
  row,
  selecting,
  selected,
  onOpen,
  onToggle,
  onStartSelecting,
}: {
  row: ChatSummary;
  selecting: boolean;
  selected: boolean;
  onOpen: (id: string) => void;
  onToggle: (id: string) => void;
  onStartSelecting: (id: string) => void;
}) {
  const isWi = row.kind === "wi";
  const last = row.last_message;
  const twin = row.twin;
  return (
    <ChatListItem
      name={isWi ? "Wi" : row.title}
      avatarSrc={row.avatar.url ?? undefined}
      wi={isWi}
      lastMessage={last?.preview ?? row.subtitle ?? ""}
      time={formatListTime(last?.at ?? null)}
      ticks={last?.ticks ? TICK_STATUS[last.ticks] : undefined}
      // The Wi row never shows a count (P7).
      unread={isWi ? 0 : row.unread}
      pinned={row.pinned_at !== null}
      twinPaused={isMyExpertChat(row) && twin !== null && !(twin.enabled && twin.global_enabled)}
      youAsked={row.you_asked}
      selectionMode={selecting}
      selected={selected}
      onPress={() => (selecting ? onToggle(row.id) : onOpen(row.id))}
      onLongPress={() => (selecting ? onToggle(row.id) : onStartSelecting(row.id))}
    />
  );
}
