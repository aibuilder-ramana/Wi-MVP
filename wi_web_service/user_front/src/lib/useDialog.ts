"use client";
// A modal dialog's keyboard and scroll behaviour (owner, 2026-12-20), for the booking
// sheet and the sign-in box: focus moves into the dialog when it opens, Tab and
// Shift+Tab stay inside it, focus goes back to what opened it when it closes, and the
// page behind doesn't scroll while it is open. Escape stays with each dialog.
import { type RefObject, useEffect } from "react";

const FOCUSABLE = [
  "a[href]", "button:not([disabled])", "textarea:not([disabled])", "input:not([disabled]):not([type=hidden])",
  "select:not([disabled])", "[tabindex]:not([tabindex='-1'])",
].join(",");

function focusables(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => el.offsetParent !== null);
}

/** `initial`: what to focus first (else the first control that isn't a Close button). */
export function useDialog(ref: RefObject<HTMLElement | null>, open: boolean, initial?: () => HTMLElement | null): void {
  useEffect(() => {
    const root = ref.current;
    if (!open || !root) return;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const first = initial?.() ?? focusables(root).find((el) => el.getAttribute("aria-label") !== "Close") ?? root;
    if (first === root && !root.hasAttribute("tabindex")) root.setAttribute("tabindex", "-1");
    first.focus({ preventScroll: true });

    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const items = focusables(root);
      if (!items.length) {
        event.preventDefault();
        return;
      }
      const [head, tail] = [items[0], items[items.length - 1]];
      const active = document.activeElement;
      if (event.shiftKey && (active === head || !root.contains(active))) {
        event.preventDefault();
        tail.focus();
      } else if (!event.shiftKey && (active === tail || !root.contains(active))) {
        event.preventDefault();
        head.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      if (opener?.isConnected) opener.focus({ preventScroll: true });
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per opening
  }, [open]);
}
