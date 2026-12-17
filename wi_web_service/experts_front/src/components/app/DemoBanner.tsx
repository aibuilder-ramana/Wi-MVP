"use client";
// While the owner acts as a demo expert: one line across the expert app saying
// whose inbox this is, with Switch and Stop. Nobody else ever sees it.
import Link from "next/link";
import { useState } from "react";
import { actAs, useDemoInbox } from "@/lib/demo-inbox";

export function DemoBanner() {
  const inbox = useDemoInbox();
  const [busy, setBusy] = useState(false);
  const acting = inbox?.experts.find((e) => e.id === inbox.acting);
  if (!acting) return null;
  const stop = async () => {
    setBusy(true);
    await actAs(null);
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a full load: every screen and stream starts again as the new expert
    window.location.assign("/experts/demo-inbox");
  };
  return (
    <div role="status" className="flex items-center gap-3 bg-ink px-4 py-2 text-[13px] text-surface-card">
      <span className="min-w-0 flex-1 truncate">
        Viewing as <strong className="font-semibold">{acting.name}</strong> · demo expert
      </span>
      <Link href="/demo-inbox" className="font-medium text-surface-card underline-offset-2 hover:underline">Switch</Link>
      <button type="button" disabled={busy} onClick={() => void stop()}
              className="rounded-pill bg-surface-card px-3 py-1 font-semibold text-ink hover:opacity-90">
        Stop
      </button>
    </div>
  );
}
