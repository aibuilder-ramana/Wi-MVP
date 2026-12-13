// design-system/components/Menu/README.md
// The ⋮ drop-down: a button that opens a short list of actions.
// No items, no menu: the button is not rendered (nothing empty, anywhere).
// Keyboard: Enter/Space/ArrowDown open; arrows, Home, End move; Escape closes
// and returns focus to the button; Tab or a click outside closes.
"use client";

import { Fragment, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { cn } from "./cn";
import { MoreVerticalIcon } from "./icons";

export type MenuItem = {
  id: string;
  label: string;
  icon?: ReactNode;
  onSelect: () => void;
  /** Shown but not available yet: muted, announced as unavailable, does nothing. */
  disabled?: boolean;
  /** "danger": destructive action, in red, after a separator (the last item, by convention). */
  tone?: "default" | "danger";
};

export function Menu({
  items,
  label = "More options",
}: {
  items: MenuItem[];
  /** Accessible name of the ⋮ button. */
  label?: string;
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

  // Nothing to open: no button at all (rule: no empty menus).
  if (items.length === 0) return null;

  const firstDanger = items.findIndex((item) => item.tone === "danger");

  return (
    <div ref={root} className="relative">
      <button
        ref={trigger}
        type="button"
        aria-label={label}
        aria-haspopup="menu"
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
          role="menu"
          aria-label={label}
          onKeyDown={onPanelKey}
          className="absolute right-0 top-full z-20 mt-1 flex min-w-56 flex-col rounded-xl border border-border-subtle bg-surface-card py-1 shadow-card animate-[wiPop_0.2s_ease-out]"
        >
          {items.map((item, i) => (
            <Fragment key={item.id}>
              {i === firstDanger && i > 0 && <div role="separator" className="my-1 border-t border-border-subtle" />}
              <button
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
                    : item.tone === "danger"
                      ? "text-danger-text hover:bg-tint-selected focus-visible:bg-tint-selected"
                      : "text-ink hover:bg-tint-selected focus-visible:bg-tint-selected",
                )}
              >
                {item.icon && (
                  <span className={cn("shrink-0", item.tone === "danger" ? "text-danger-text" : "text-brand-blue")}>
                    {item.icon}
                  </span>
                )}
                {item.label}
              </button>
            </Fragment>
          ))}
        </div>
      )}
    </div>
  );
}
