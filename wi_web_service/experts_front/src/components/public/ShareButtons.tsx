"use client";
// Sharing an expert's page with one person: WhatsApp, email, or the phone's own share sheet.
// Owner, 2026-12-31: no LinkedIn or X for now - both opened a public post, not a message.
// The same buttons on the public page's Wi card and on the expert's Profile.
import { useSyncExternalStore } from "react";

const shareButton =
  "inline-flex h-8 items-center rounded-md border border-border-control bg-surface-card px-3 text-[13px] font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink";

// The share sheet exists on phones and some desktop browsers; read after hydration, so the
// static page and the browser agree.
const noSubscribe = () => () => {};
function useCanShare(): boolean {
  return useSyncExternalStore(noSubscribe, () => typeof navigator.share === "function", () => false);
}

export function ShareButtons({ name, first, url }: { name: string; first: string; url: string }) {
  const canShare = useCanShare();
  const pitch = `Have a question? Ask ${first} on Wi:`;
  const share = async () => {
    try {
      await navigator.share({ title: `${name} on Wi`, text: pitch, url });
    } catch { /* closed without sharing */ }
  };
  return (
    <>
      <a href={`https://wa.me/?text=${encodeURIComponent(`${pitch} ${url}`)}`} target="_blank" rel="noopener noreferrer"
         className={shareButton}>
        WhatsApp
      </a>
      <a href={`mailto:?subject=${encodeURIComponent(`Ask ${first} on Wi`)}&body=${encodeURIComponent(`${pitch} ${url}`)}`}
         className={shareButton}>
        Email
      </a>
      {canShare && (
        <button type="button" onClick={() => void share()} className={shareButton}>
          Share…
        </button>
      )}
    </>
  );
}
