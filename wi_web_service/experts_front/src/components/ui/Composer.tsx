// design-system/components/Composer/README.md
// The message box at the bottom of a chat: a growing text field + send button,
// with an optional status strip above it ("Priya will reply personally.").
"use client";

import { useRef, useState, type KeyboardEvent } from "react";
import { cn } from "./cn";
import { SendIcon } from "./icons";

export function Composer({
  onSend,
  onChange,
  placeholder = "Message",
  notice,
  disabled = false,
  sendLabel = "Send message",
}: {
  /** Return false asynchronously when a rejected message should stay in the composer. */
  onSend: (text: string) => void | Promise<boolean | void>;
  /** Called with the text on every edit (and with "" after sending): the screen sends "typing…" from it. */
  onChange?: (text: string) => void;
  placeholder?: string;
  /** Status strip above the field, announced politely when it changes. */
  notice?: string;
  disabled?: boolean;
  sendLabel?: string;
}) {
  const [text, setText] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  const canSend = !disabled && text.trim().length > 0;

  const grow = () => {
    const el = field.current;
    if (!el) return;
    el.style.height = "auto";
    // scrollHeight leaves out the borders: without them the field scrolls by 2px.
    el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`;
  };

  const send = () => {
    if (!canSend) return;
    const result = onSend(text.trim());
    if (result instanceof Promise) {
      void result.then((sent) => {
        if (sent === false) {
          setText((current) => current || text);
          requestAnimationFrame(grow);
        }
      });
    }
    setText("");
    onChange?.("");
    // Wait for React to clear the value before measuring.
    requestAnimationFrame(grow);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    // Desktop: Enter sends, Shift+Enter is a new line. On a phone keyboard Enter stays a new line.
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && window.matchMedia("(pointer: fine)").matches) {
      e.preventDefault();
      send();
    }
  };

  return (
    <div className="border-t border-border-subtle bg-surface-card pb-safe">
      <p
        aria-live="polite"
        className={cn("caption m-0 border-b border-border-info bg-tint-blue-soft px-4 py-2 text-ink-strong-blue", !notice && "hidden")}
      >
        {notice}
      </p>
      <div className="flex items-end gap-2 p-3">
        <textarea
          ref={field}
          rows={1}
          value={text}
          disabled={disabled}
          placeholder={placeholder}
          aria-label={placeholder}
          enterKeyHint="send"
          onChange={(e) => {
            setText(e.target.value);
            onChange?.(e.target.value);
            grow();
          }}
          onKeyDown={onKeyDown}
          className="body-lg min-h-touch max-h-32 flex-1 resize-none rounded-xl border border-border-control bg-surface-page px-4 py-2.5 text-ink placeholder:text-text-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue disabled:cursor-not-allowed"
        />
        <button
          type="button"
          aria-label={sendLabel}
          disabled={!canSend}
          onClick={send}
          className={cn(
            "inline-flex size-11 shrink-0 items-center justify-center rounded-full focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-blue",
            canSend ? "bg-brand-blue text-white" : "cursor-not-allowed bg-disabled-fill text-disabled-ink",
          )}
        >
          <SendIcon />
        </button>
      </div>
    </div>
  );
}
