"use client";
// The owner's demo-expert inbox (owner, 2026-12-17: "option B"): pick a demo
// expert and the expert app opens as them - their chats, their replies, their
// calendar - to try the expert side of a chat end to end. Only the accounts in
// DEMO_INBOX_OWNER_IDS see anything here; the server decides (demo_inbox.py).
import { useEffect, useState } from "react";
import { ArrowLeftIcon, CheckIcon, Logo, Spinner } from "@/components/ui";
import { actAs, loadDemoInbox, type DemoInbox } from "@/lib/demo-inbox";

export default function DemoInboxPage() {
  const [inbox, setInbox] = useState<DemoInbox | null | undefined>(undefined);
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    void loadDemoInbox(true).then(setInbox);
  }, []);

  const open = async (id: string | null) => {
    setBusy(id ?? "stop");
    const next = await actAs(id);
    if (id && next?.acting === id) {
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a full load: every screen and stream starts again as the new expert
      window.location.assign("/experts/chats");
      return;
    }
    setInbox(next);
    setBusy(null);
  };

  return (
    <div className="flex min-h-dvh w-full flex-col items-center bg-surface-page px-4 py-10 text-ink sm:py-16">
      <div className="flex w-full max-w-[560px] flex-col gap-6">
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- the user app at the site root */}
        <a href="/" className="flex items-center gap-1.5 self-start text-[13.5px] font-medium text-text-secondary no-underline hover:text-ink">
          <ArrowLeftIcon size={16} />Back to Wi
        </a>
        <div className="flex flex-col gap-2">
          <Logo size={28} />
          <h1 className="m-0 text-[26px] font-semibold tracking-[-0.02em]">Demo expert inbox</h1>
          <p className="m-0 text-[15px] leading-6 text-text-secondary">
            Open the expert app as one of the demo experts to see the chats people start with them and answer
            them. Your own chats in the Wi app stay yours.
          </p>
        </div>

        {inbox === undefined ? (
          <div className="flex justify-center py-10"><Spinner size={22} className="text-text-muted" /></div>
        ) : inbox === null || inbox.experts.length === 0 ? (
          <p className="m-0 rounded-xl border border-border-subtle bg-surface-card p-5 text-[14px] text-text-secondary">
            Nothing to open here.
          </p>
        ) : (
          <ul className="m-0 flex list-none flex-col overflow-hidden rounded-2xl border border-border-subtle bg-surface-card p-0">
            {inbox.experts.map((e, i) => {
              const now = inbox.acting === e.id;
              return (
                <li key={e.id} className={i > 0 ? "border-t border-border-subtle" : undefined}>
                  <div className="flex items-center gap-3 px-4 py-3.5">
                    <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-surface-sunk text-[13px] font-semibold text-text-secondary">
                      {e.name.split(/\s+/).map((w) => w[0]).slice(0, 2).join("")}
                    </span>
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate text-[15px] font-medium">{e.name}</span>
                      {now && <span className="flex items-center gap-1 text-[12.5px] text-success-ink"><CheckIcon size={12} />Open now</span>}
                    </span>
                    <button type="button" disabled={busy !== null} onClick={() => void open(e.id)}
                            className="inline-flex h-9 items-center rounded-lg bg-brand-blue px-3.5 text-[13.5px] font-semibold text-white hover:opacity-90 disabled:opacity-60">
                      {busy === e.id ? <Spinner size={14} /> : now ? "Go to inbox" : "Open inbox"}
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}

        {inbox?.acting && (
          <button type="button" disabled={busy !== null} onClick={() => void open(null)}
                  className="self-start text-[14px] font-medium text-text-secondary underline-offset-4 hover:text-ink hover:underline">
            Stop viewing as a demo expert
          </button>
        )}
      </div>
    </div>
  );
}
