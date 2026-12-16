// design-system/components/ChatListItem/README.md
// One row of the chat list, like WhatsApp: avatar, name, last line, time,
// unread count, pin. Long-press (or right-click / the context-menu key)
// starts selection.
"use client";

import { useRef, type PointerEvent } from "react";
import { Avatar } from "./Avatar";
import { cn } from "./cn";
import { BotOffIcon, CheckIcon, PinIcon } from "./icons";
import { Ticks, type TickStatus } from "./Ticks";

const LONG_PRESS_MS = 500;
/** Finger travel (px) that turns a press into a scroll. */
const MOVE_TOLERANCE = 10;

export function ChatListItem({
  name,
  avatarSrc,
  wi = false,
  lastMessage,
  time,
  ticks,
  unread = 0,
  pinned = false,
  twinPaused = false,
  youAsked = false,
  selectionMode = false,
  selected = false,
  current = false,
  action,
  onPress,
  onLongPress,
}: {
  /** Expert, user, or "Wi" for the agent. No name: "Wi user". */
  name: string;
  avatarSrc?: string;
  /** The Wi agent chat: the logo as avatar. */
  wi?: boolean;
  /** One line; the row cuts it with "…". */
  lastMessage: string;
  /** Already formatted: "4:32 PM", "Yesterday", "3 Dec". */
  time: string;
  /** Only when the last message is mine. */
  ticks?: TickStatus;
  unread?: number;
  pinned?: boolean;
  /** Expert's view: the twin is off in this chat. */
  twinPaused?: boolean;
  /** Expert's view: this is a chat where the expert is the one asking. */
  youAsked?: boolean;
  selectionMode?: boolean;
  selected?: boolean;
  /** The chat open in the right pane (two-pane chats on a wide screen). */
  current?: boolean;
  /** An optional quiet action at the bottom-right of the row ("Open"); its own button, never nested. */
  action?: { label: string; onClick: () => void };
  /** Tap (open the chat, or toggle the row in selection mode). */
  onPress: () => void;
  onLongPress?: () => void;
}) {
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const origin = useRef({ x: 0, y: 0 });
  const fired = useRef(false);

  const cancel = () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
  };
  const fire = () => {
    if (fired.current) return;
    fired.current = true;
    onLongPress?.();
  };
  const onPointerDown = (e: PointerEvent) => {
    // Every new press starts clean (a right-click leaves `fired` set, and no click follows it).
    fired.current = false;
    if (!onLongPress || (e.pointerType === "mouse" && e.button !== 0)) return;
    origin.current = { x: e.clientX, y: e.clientY };
    cancel();
    timer.current = setTimeout(fire, LONG_PRESS_MS);
  };
  const onPointerMove = (e: PointerEvent) => {
    if (Math.hypot(e.clientX - origin.current.x, e.clientY - origin.current.y) > MOVE_TOLERANCE) cancel();
  };

  const hasUnread = unread > 0;
  return (
    <li className="relative list-none">
      <button
        type="button"
        aria-pressed={selectionMode ? selected : undefined}
        aria-current={current ? "true" : undefined}
        onClick={() => {
          // The click that ends a long press must not also open the chat.
          if (fired.current) {
            fired.current = false;
            return;
          }
          onPress();
        }}
        onContextMenu={(e) => {
          if (!onLongPress) return;
          e.preventDefault();
          cancel();
          fire();
        }}
        onKeyDown={() => {
          fired.current = false;
        }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={cancel}
        onPointerLeave={cancel}
        onPointerCancel={cancel}
        className={cn(
          "flex min-h-touch w-full select-none items-center gap-3 border-b border-border-subtle px-4 py-3 text-left text-ink focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-blue",
          action && "pb-12",
          selected || current ? "bg-tint-selected" : "bg-surface-card hover:bg-tint-selected",
        )}
      >
        <span className="relative shrink-0">
          <Avatar name={name} src={avatarSrc} logo={wi} size="list" />
          {selected && (
            <span className="absolute -right-0.5 -bottom-0.5 inline-flex size-5 items-center justify-center rounded-full border-2 border-surface-card bg-brand-blue text-white">
              <CheckIcon size={12} strokeWidth={3} />
            </span>
          )}
        </span>

        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="flex items-center gap-2">
            <span className="label min-w-0 truncate">{name}</span>
            {youAsked && (
              <span className="tag shrink-0 rounded-pill bg-tint-blue px-2 py-0.5 whitespace-nowrap text-text-chip">
                You asked
              </span>
            )}
          </span>
          <span className="flex items-center gap-1 text-text-secondary">
            {ticks && <Ticks status={ticks} />}
            <span className="caption min-w-0 truncate">{lastMessage}</span>
          </span>
        </span>

        <span className="flex shrink-0 flex-col items-end gap-1.5 self-stretch">
          <span className={cn("meta", hasUnread ? "font-semibold text-brand-blue" : "text-text-muted")}>{time}</span>
          <span className="flex min-h-5 items-center gap-1.5">
            {twinPaused && (
              <span className="text-text-muted">
                <BotOffIcon size={16} />
                <span className="sr-only">AI twin paused</span>
              </span>
            )}
            {pinned && (
              <span className="text-text-muted">
                <PinIcon size={16} />
                <span className="sr-only">Pinned</span>
              </span>
            )}
            {hasUnread && (
              <>
                <span
                  aria-hidden="true"
                  className="tag inline-flex min-w-5 items-center justify-center rounded-pill bg-unread-badge px-1.5 py-0.5 text-unread-badge-ink"
                >
                  {unread > 99 ? "99+" : unread}
                </span>
                <span className="sr-only">{unread} unread messages</span>
              </>
            )}
          </span>
        </span>
      </button>
      {action && (
        <button
          type="button"
          onClick={(event) => {
            event.stopPropagation();
            action.onClick();
          }}
          className="action-text absolute right-2 bottom-1 inline-flex min-h-touch items-center rounded-md px-2 text-brand-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
        >
          {action.label}
        </button>
      )}
    </li>
  );
}
