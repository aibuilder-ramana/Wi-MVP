"use client";
// The Consultations sheet (00-producto.md §5.6): "Consultations with {First name}", one row per consultation the
// expert offers (duration, price, chevron), one open at a time. The open row says "Book {N} min" with Cancel
// (closes the row) and OK (closes the sheet and starts the simulated coordination in the chat: POST /consultation).
// If that fails the sheet comes back with the row still open and the reason. The list is read from the store
// (`GET /api/chats/{id}/expert`), reloaded every time the sheet opens.
import { useEffect, useRef, useState } from "react";
import { Button, ConsultationRow, Sheet, Spinner } from "@/components/ui";
import { bookConsultation, loadExpertProfile, useExpertProfile } from "@/lib/chats/store";

const FAILED_TEXT: Record<"invalid_offering" | "error", string> = {
  invalid_offering: "That consultation isn't offered any more. Pick another one.",
  error: "We couldn't start the booking. Please try again.",
};

export function ConsultationsSheet({
  chatId,
  firstName,
  open,
  onOpenChange,
  onBooked,
}: {
  chatId: string;
  firstName: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The twin's reply is on its way: the chat should show it. */
  onBooked?: () => void;
}) {
  const entry = useExpertProfile(chatId);
  const [expanded, setExpanded] = useState<number | null>(null);
  const [failed, setFailed] = useState<"invalid_offering" | "error" | null>(null);
  const wasOpen = useRef(false);

  // Each time it opens: fresh list, nothing expanded, no old error (unless it reopened because the booking failed).
  useEffect(() => {
    if (open && !wasOpen.current) void loadExpertProfile(chatId);
    wasOpen.current = open;
  }, [open, chatId]);

  const close = () => {
    // The dialog also reports the close we asked for ("OK"): only a close from the person resets the sheet.
    if (!open) return;
    onOpenChange(false);
    setExpanded(null);
    setFailed(null);
  };

  const book = async (minutes: number) => {
    onOpenChange(false);
    setFailed(null);
    const result = await bookConsultation(chatId, minutes);
    if (result === "ok") {
      setExpanded(null);
      onBooked?.();
      return;
    }
    setFailed(result);
    if (result === "invalid_offering") setExpanded(null);
    onOpenChange(true);
  };

  const profile = entry?.profile ?? null;
  const offerings = profile?.offerings ?? [];

  let content;
  if (!profile && (!entry || entry.status === "loading")) {
    content = (
      <div className="flex justify-center py-6">
        <Spinner size={24} className="text-brand-blue" />
      </div>
    );
  } else if (!profile) {
    content = (
      <div className="flex flex-col items-center gap-4 py-2">
        <p className="body m-0 text-text-secondary">We couldn&apos;t load the consultations.</p>
        <Button size="compact" onClick={() => void loadExpertProfile(chatId)}>
          Try again
        </Button>
      </div>
    );
  } else if (offerings.length === 0) {
    content = <p className="body m-0 py-2 text-text-secondary">No consultations yet.</p>;
  } else {
    content = (
      <ul className="m-0 flex list-none flex-col gap-2 p-0">
        {offerings.map((o) => (
          <li key={o.duration_minutes}>
            <ConsultationRow
              duration={`${o.duration_minutes} min`}
              price={o.price}
              expanded={expanded === o.duration_minutes}
              onToggle={() => setExpanded(expanded === o.duration_minutes ? null : o.duration_minutes)}
              onCancel={() => setExpanded(null)}
              onConfirm={() => void book(o.duration_minutes)}
            />
          </li>
        ))}
      </ul>
    );
  }

  return (
    <Sheet open={open} onClose={close} title={`Consultations with ${firstName}`}>
      <div className="flex flex-col gap-3">
        {failed && (
          <p role="alert" className="caption m-0 font-semibold text-warning-ink">
            {FAILED_TEXT[failed]}
          </p>
        )}
        {content}
      </div>
    </Sheet>
  );
}
