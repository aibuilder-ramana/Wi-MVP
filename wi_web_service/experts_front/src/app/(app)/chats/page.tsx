"use client";
// The chat list: like WhatsApp. Everything it shows comes from the
// store (src/lib/chats/store.ts); this screen only adds the selection mode (long-press / right-click),
// the multi pin and the twin on/off.
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { AppShell } from "@/components/app/AppShell";
import { ChatView } from "@/components/app/ChatView";
import { WiChat } from "@/components/app/WiChat";
import { useWide } from "@/lib/use-wide";
import {
  Button,
  Callout,
  ChatListHeader,
  ChatListItem,
  ChatListSkeleton,
  ChatPane,
  CheckIcon,
  MessageCircleIcon,
  PinIcon,
  PinOffIcon,
  SelectionBar,
  type MenuItem,
  type SelectionAction,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { setGlobalTwin } from "@/lib/api/chats";
import { formatListTime, tickStatus } from "@/lib/chats/format";
import { setSessionTwin, useSession } from "@/lib/chats/session";
import { useExpert } from "@/lib/expert/store";
import {
  applyChatRows,
  loadChatList,
  pinChatRows,
  setChatTwinEnabled,
  useChatList,
  useChats,
} from "@/lib/chats/store";
import type { ChatSummary, TodayConsultation } from "@/lib/chats/types";
import { previewOf, useWiHistory, type WiHistory } from "@/lib/chats/wi-history";

/** A chat where I am the expert (the only ones with a twin I can switch). */
const isMyExpertChat = (row: ChatSummary) => row.kind === "expert" && row.role === "expert" && row.twin !== null;

const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

/** Open a chat (or none) by changing the address in place: no navigation, no reload
 *  (owner, 2026-12-17). The server serves this page for /experts/chats/<id>. */
function showChat(id: string | null, replace = false) {
  const url = id ? `${BASE_PATH}/chats/${encodeURIComponent(id)}` : `${BASE_PATH}/chats`;
  if (replace) window.history.replaceState(null, "", url);
  else window.history.pushState(null, "", url);
}

export default function Chats() {
  const wide = useWide();
  // The open chat is the address: /chats/<id>. A wide screen shows it next to the
  // list; a phone shows it on its own (the layout hides the tab bar there).
  const pathname = usePathname() ?? "";
  const openChat = pathname.startsWith("/chats/") ? decodeURIComponent(pathname.slice("/chats/".length)) || null : null;
  // An old link (/chats?c=<id>): the same chat at its real address, in place.
  useEffect(() => {
    const c = new URLSearchParams(window.location.search).get("c");
    if (c) showChat(c, true);
  }, []);
  const router = useRouter();
  const session = useSession();
  const isExpert = session.status === "ready" && session.isExpert;
  const features = useExpert().expert?.features;
  const globalTwinOn = session.status === "ready" ? (session.me.twin?.enabled ?? true) : true;
  const list = useChatList();
  const today = useChats((s) => s.today);
  const listStatus = useChats((s) => s.listStatus);

  const [selected, setSelected] = useState<ReadonlySet<string>>(() => new Set());
  const [selectMode, setSelectMode] = useState(false);
  const [allMode, setAllMode] = useState(false);
  const [busy, setBusy] = useState(false);
  // What the twin switch asked for, shown while the request is on its way.
  const [twinPending, setTwinPending] = useState<boolean | null>(null);
  const [error, setError] = useState("");

  // The Wi row shows the last real message of the user's conversation with Wi (D35), read once on open.
  const { history: wiHistory } = useWiHistory(session.status === "ready");
  // The expert app is the expert's side (owner, 2026-12-17): an expert sees only the chats they
  // answer; their own chats with experts and with Wi live in the user app.
  const rows = (list ?? []).filter((row) => !isExpert || (row.kind === "expert" && row.role === "expert"));
  const calendar = features?.calendar ?? false;
  // "Starting soon" goes first in "Needs you" (N07).
  const needsRows = isExpert
    ? [...rows.filter((row) => row.needs_you)].sort(
        (a, b) => Number(b.needs_you_reason === "starting_soon") - Number(a.needs_you_reason === "starting_soon"),
      )
    : [];
  const todayRows = isExpert ? today : [];
  const selectedRows = rows.filter((row) => selected.has(row.id));
  const selecting = selectMode || selectedRows.length > 0;
  const myExpertRows = rows.filter(isMyExpertChat);
  // "Select all chats" is on while exactly all my expert chats are marked (and nothing else).
  const global =
    isExpert &&
    allMode &&
    selecting &&
    selectedRows.length === myExpertRows.length &&
    selectedRows.every(isMyExpertChat);

  const clearSelection = useCallback(() => {
    setSelectMode(false);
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

  function startSelecting() {
    setAllMode(false);
    setSelected(new Set());
    setSelectMode(true);
  }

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

  async function run(action: () => Promise<void>, leave = true) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await action();
      // A switch stays in sight to show its new state; the actions that are done (Pin) leave the selection.
      if (leave) clearSelection();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "We couldn't do that. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const allPinned = selecting && selectedRows.every((row) => row.pinned_at !== null);
  const actions: SelectionAction[] = [];
  if (selectedRows.length > 0 && !global) {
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
  // The twin switch only when every marked chat is one where I am the expert. It shows "on" when all marked chats
  // have the twin on (with "Select all chats": the global twin) and asks for the opposite of what it shows.
  if (selectedRows.length > 0 && selectedRows.every(isMyExpertChat)) {
    const twinOn = global ? globalTwinOn : selectedRows.every((row) => row.twin?.enabled);
    actions.push({
      id: "twin",
      label: "AI twin",
      switch: {
        checked: twinPending ?? twinOn,
        disabled: busy,
        onChange: (turnOn) =>
          void run(async () => {
            setTwinPending(turnOn);
            try {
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
            } finally {
              setTwinPending(null);
            }
          }, false),
      },
    });
  }

  // The expert's ⋮ (with the calendar flag): enter selection mode with nothing picked yet.
  const menuItems: MenuItem[] =
    isExpert && features?.calendar
      ? [{ id: "select", label: "Select chats", icon: <CheckIcon />, onSelect: startSelecting }]
      : [];

  const header = selecting ? (
    <SelectionBar
      count={selectedRows.length}
      onClose={clearSelection}
      actions={actions}
      selectAll={isExpert && myExpertRows.length > 0 ? { checked: global, onToggle: toggleAll } : undefined}
    />
  ) : (
    <ChatListHeader menuItems={menuItems} />
  );

  // A phone with a chat open: the chat has the screen (back closes it: /chats).
  if (!wide && openChat) return <OpenChat chatId={openChat} onClose={() => showChat(null)} />;

  return (
    <AppShell title="Chats" active="chats" header={header} flush
              detail={wide ? <OpenChat chatId={openChat} onClose={() => showChat(null)} /> : undefined}>
      <ChatRows
        rows={withWiPreview(rows, wiHistory)}
        needsRows={needsRows}
        todayRows={todayRows}
        calendar={calendar}
        isExpert={isExpert}
        loaded={list !== null}
        failed={listStatus === "error"}
        selecting={selecting}
        selected={selected}
        onOpen={(id) => showChat(id)}
        onOpenConsultation={(id) => router.push(`/consultation?id=${encodeURIComponent(id)}`)}
        onToggle={toggleRow}
        onStartSelecting={(id) => {
          setAllMode(false);
          setSelected(new Set([id]));
        }}
        error={error}
        current={wide ? openChat : null}
      />
    </AppShell>
  );
}

function ChatRows({
  rows,
  needsRows,
  todayRows,
  calendar,
  isExpert,
  loaded,
  failed,
  selecting,
  selected,
  error,
  current,
  onOpen,
  onOpenConsultation,
  onToggle,
  onStartSelecting,
}: {
  rows: ChatSummary[];
  needsRows: ChatSummary[];
  todayRows: TodayConsultation[];
  calendar: boolean;
  isExpert: boolean;
  loaded: boolean;
  failed: boolean;
  selecting: boolean;
  selected: ReadonlySet<string>;
  error: string;
  /** The chat open in the right pane (wide screen), highlighted. */
  current?: string | null;
  onOpen: (id: string) => void;
  onOpenConsultation: (id: string) => void;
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

  // While choosing rows, everything is one selectable list (the two Home sections are for reading).
  const needs = selecting ? [] : needsRows;
  // With Calendar the backend stops sending `today`, and this guard keeps it out even if a cached list has it.
  const today = selecting || calendar ? [] : todayRows;
  const sectionIds = new Set([...needs.map((row) => row.id), ...today.map((item) => item.chat_id)]);
  const rest = selecting ? rows : rows.filter((row) => !sectionIds.has(row.id));
  const empty = isExpert && !selecting && rows.every((row) => row.kind === "wi");

  return (
    <>
      {error && (
        <div className="p-4">
          <Callout variant="consent">{error}</Callout>
        </div>
      )}
      {empty && (
        <p className="body m-0 px-5 py-6 text-text-secondary">
          You&apos;re all set. Your twin answers as you; Wi will tell you when someone needs you.
        </p>
      )}
      {needs.length > 0 && (
        <HomeSection title="Needs you">
          {needs.map((row) => {
            const consultation = row.consultation_id;
            const opensConsultation = consultation !== null && consultation !== undefined
              && (row.needs_you_reason === "starting_soon" || row.needs_you_reason === "booking_unconfirmed");
            const open = opensConsultation ? () => onOpenConsultation(consultation) : () => onOpen(row.id);
            return (
              <ChatListItem
                key={row.id}
                current={!selecting && current === row.id}
                name={row.title}
                avatarSrc={row.avatar.url ?? undefined}
                lastMessage={needsLine(row)}
                time={formatListTime(row.last_message?.at ?? null)}
                ticks={tickStatus(row.last_message?.ticks)}
                unread={row.unread}
                pinned={row.pinned_at !== null}
                twinPaused={isMyExpertChat(row) && row.twin !== null && !(row.twin.enabled && row.twin.global_enabled)}
                youAsked={row.you_asked}
                action={row.needs_you_reason === "starting_soon" && opensConsultation
                  ? { label: "Open", onClick: open }
                  : undefined}
                onPress={open}
              />
            );
          })}
        </HomeSection>
      )}
      {today.length > 0 && (
        <HomeSection title="Today">
          {today.map((item) => (
            <ChatListItem
              key={item.chat_id}
              name={item.title}
              avatarSrc={item.avatar.url ?? undefined}
              lastMessage={item.duration_minutes
                ? `${item.duration_minutes} min consultation`
                : "Consultation today"}
              time={formatListTime(item.starts_at)}
              onPress={() => onOpen(item.chat_id)}
            />
          ))}
        </HomeSection>
      )}
      <ul className="m-0 p-0">
        {rest.map((row) => (
          <ChatRow
            key={row.id}
            row={row}
            selecting={selecting}
            selected={selected.has(row.id)}
            current={!selecting && current === row.id}
            onOpen={onOpen}
            onToggle={onToggle}
            onStartSelecting={onStartSelecting}
          />
        ))}
      </ul>
    </>
  );
}

function HomeSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title}>
      <h2 className="label m-0 px-4 pt-4 pb-2 text-text-secondary">{title}</h2>
      <ul className="m-0 p-0">{children}</ul>
    </section>
  );
}

/** The Wi row with the last message of the conversation with Wi; the server's fixed preview until it is read. */
function withWiPreview(rows: ChatSummary[], history: WiHistory): ChatSummary[] {
  if (history.status !== "ready") return rows;
  const last = history.messages[history.messages.length - 1];
  return rows.map((row) =>
    row.kind === "wi"
      ? { ...row, last_message: { preview: previewOf(last.text), sender: last.role, at: last.at, ticks: null } }
      : row,
  );
}

/** Why this chat needs the expert, in the list's one small line. */
function needsLine(row: ChatSummary): string {
  switch (row.needs_you_reason) {
    case "twin_cannot_answer":
      return "Your twin couldn't answer";
    case "unread_twin_paused":
      return "Waiting for your reply";
    case "booking_unconfirmed":
      return "New booking to check";
    case "starting_soon":
      return "Starting soon";
    default:
      return row.last_message?.preview ?? row.subtitle ?? "";
  }
}

function ChatRow({
  row,
  selecting,
  selected,
  current = false,
  onOpen,
  onToggle,
  onStartSelecting,
}: {
  row: ChatSummary;
  selecting: boolean;
  selected: boolean;
  current?: boolean;
  onOpen: (id: string) => void;
  onToggle: (id: string) => void;
  onStartSelecting: (id: string) => void;
}) {
  const isWi = row.kind === "wi";
  const last = row.last_message;
  const twin = row.twin;
  return (
    <ChatListItem
      current={current}
      name={isWi ? "Wi" : row.title}
      avatarSrc={row.avatar.url ?? undefined}
      wi={isWi}
      lastMessage={last?.preview ?? row.subtitle ?? ""}
      time={formatListTime(last?.at ?? null)}
      ticks={tickStatus(last?.ticks)}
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


/** The right pane of the two-pane chats: the open chat, or a prompt to pick one. */
function OpenChat({ chatId, onClose }: { chatId: string | null; onClose: () => void }) {
  if (!chatId) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 bg-surface-page text-center">
        <span className="flex size-14 items-center justify-center rounded-2xl border border-border-subtle bg-surface-card text-text-secondary shadow-card [&_svg]:size-6">
          <MessageCircleIcon />
        </span>
        <h2 className="m-0 text-[17px] font-semibold text-ink">Select a chat</h2>
        <p className="m-0 max-w-[280px] text-[14px] leading-5 text-text-secondary">
          Pick a conversation on the left to read it and reply.
        </p>
      </div>
    );
  }
  return (
    <ChatPane.Provider value={{ close: onClose }}>
      {chatId === "wi" ? <WiChat /> : <ChatView key={chatId} chatId={chatId} />}
    </ChatPane.Provider>
  );
}
