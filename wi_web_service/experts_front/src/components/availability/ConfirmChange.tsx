"use client";
// Ask, do, and offer Undo.
import { useState } from "react";
import { Button, TextAction } from "@/components/ui";
import type { Change } from "./actions";

export function ConfirmChange({ change, onDone, onClose }: {
  change: Change;
  onDone: () => void;
  onClose: () => void;
}) {
  const [undo, setUndo] = useState<(() => Promise<unknown>) | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
      onDone();
    } catch {
      setError("That didn't work. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div aria-live="polite" className="flex flex-col gap-2 rounded-xl bg-surface-subtle p-3.5">
      {undo ? (
        <div className="flex items-center justify-between gap-3">
          <span className="label text-ink">{change.done}</span>
          <TextAction onClick={() => void run(async () => { await undo(); onClose(); })}>Undo</TextAction>
        </div>
      ) : (
        <>
          <strong className="text-[14px] text-ink">{change.title}</strong>
          <p className="caption m-0 text-text-secondary">{change.body}</p>
          <div className="flex gap-2">
            <Button size="compact" busy={busy}
                    onClick={() => void run(async () => { const back = await change.apply(); setUndo(() => back); })}>
              {change.yes}
            </Button>
            <Button size="compact" variant="secondary" onClick={onClose}>Never mind</Button>
          </div>
        </>
      )}
      {error && <p role="alert" className="caption m-0 text-warning-ink">{error}</p>}
    </div>
  );
}
