// design-system/components/Menu/README.md
// The ⋮ drop-down: a button that opens a short list of actions.
// Keyboard: Enter/Space/ArrowDown open; arrows, Home, End move; Escape closes
// and returns focus to the button; Tab or a click outside closes.
"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { cn } from "./cn";
import { MoreVerticalIcon } from "./icons";

export type MenuItem = {
  id: string;
  label: string;
  icon?: ReactNode;
  onSelect: () => void;
  /** Shown but not available yet: muted, announced as unavailable, does nothing. */
  disabled?: boolean;
};

export function Menu({
  items,
  label = "More options",
  emptyText = "Nothing here yet",
}: {
  items: MenuItem[];
  /** Accessible name of the ⋮ button. */
  label?: string;
  /** Shown when there are no items (the chat list menu is empty for now). */
  emptyText?: string;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const panelId = useId();
  const [start, setStart] = useState<"first" | "last">("first");

  // Focus the first (or last) item when it opens.
  useEffect(() => {
    if (!open) return;
    const list = refs.current.filter(Boolean);
    (start === "last" ? list[list.length - 1] : list[0])?.focus();
  }, [open, start]);

  // Click or tap outside closes.
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [open]);

  const close = (refocus: boolean) => {
    setOpen(false);
    if (refocus) trigger.current?.focus();
  };

  const onTriggerKey = (e: KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      setStart(e.key === "ArrowUp" ? "last" : "first");
      setOpen(true);
    }
  };

  const onPanelKey = (e: KeyboardEvent) => {
    const list = refs.current.filter((b): b is HTMLButtonElement => Boolean(b));
    const at = list.indexOf(document.activeElement as HTMLButtonElement);
    const go = (i: number) => {
      e.preventDefault();
      list[(i + list.length) % list.length]?.focus();
    };
    if (e.key === "ArrowDown") go(at + 1);
    else if (e.key === "ArrowUp") go(at - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(list.length - 1);
    else if (e.key === "Escape") {
      e.preventDefault();
      close(true);
    } else if (e.key === "Tab") setOpen(false);
  };

  return (
    <div ref={root} className="relative">
      <button
        ref={trigger}
        type="button"
        aria-label={label}
        aria-haspopup={items.length > 0 ? "menu" : "true"}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => {
          setStart("first");
          setOpen((o) => !o);
        }}
        onKeyDown={onTriggerKey}
        className="inline-flex min-h-touch min-w-touch items-center justify-center rounded-full text-ink hover:bg-tint-blue focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue"
      >
        <MoreVerticalIcon />
      </button>
      {open && (
        <div
          id={panelId}
          role={items.length > 0 ? "menu" : undefined}
          aria-label={items.length > 0 ? label : undefined}
          onKeyDown={onPanelKey}
          className="absolute right-0 top-full z-20 mt-1 flex min-w-56 flex-col rounded-xl border border-border-subtle bg-surface-card py-1 shadow-card animate-[wiPop_0.2s_ease-out]"
        >
          {items.length === 0 && <p className="body m-0 px-4 py-3 text-text-secondary">{emptyText}</p>}
          {items.map((item, i) => (
            <button
              key={item.id}
              ref={(el) => {
                refs.current[i] = el;
              }}
              type="button"
              role="menuitem"
              aria-disabled={item.disabled || undefined}
              onClick={() => {
                if (item.disabled) return;
                close(true);
                item.onSelect();
              }}
              className={cn(
                "body flex min-h-touch w-full items-center gap-3 px-4 text-left focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-blue",
                item.disabled
                  ? "cursor-not-allowed text-disabled-ink"
                  : "text-ink hover:bg-tint-selected focus-visible:bg-tint-selected",
              )}
            >
              {item.icon && <span className="shrink-0 text-brand-blue">{item.icon}</span>}
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
