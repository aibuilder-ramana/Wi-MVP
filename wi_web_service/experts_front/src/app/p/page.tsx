"use client";
// An expert's public page (owner, 2026-12-17): /experts/p/<name, e.g. gourav-singal> (or an old
// /experts/p/<expert id> link), open to
// anyone with the link, no sign-in to read it. The server serves this one page
// for every id (wi_web_service/expert_front.py); the id comes from the address.
//
//   Desktop: the profile on the left (who, about, expertise, links, how it
//   works); a sticky card on the right with the prices, the next open times,
//   Book a call and Chat.  Phone: one column, Book a call pinned at the bottom.
//
// Chat / Book a call: signed in, the chat opens here and continues in the user
// app; a visitor signs up first (WhatsApp, in the user app) and comes back here.
// The expert on their own page sees it as others do, with "Copy link" instead.
import { useEffect, useState } from "react";
import { Logo, Spinner } from "@/components/ui";
import { apiFetch } from "@/lib/api/client";

import { type PublicExpert } from "@/components/public/DesktopProfile";
import { ExpertPage } from "@/components/public/ExpertPage";


/** The id in /experts/p/<id> (or ?id=, for a local preview). */
function idFromAddress(): string {
  const match = window.location.pathname.match(/\/p\/([^/?#]+)/);
  return decodeURIComponent(match?.[1] ?? new URLSearchParams(window.location.search).get("id") ?? "");
}

export default function PublicExpertPage() {
  const [id, setId] = useState("");
  const [data, setData] = useState<PublicExpert | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    const found = idFromAddress();
    const later = window.setTimeout(() => setId(found), 0);
    if (!found) {
      window.clearTimeout(later);
      const none = window.setTimeout(() => setMissing(true), 0);
      return () => window.clearTimeout(none);
    }
    apiFetch<PublicExpert>(`/api/public/experts/${encodeURIComponent(found)}`)
      .then(setData, () => setMissing(true));
    return () => window.clearTimeout(later);
  }, []);

  useEffect(() => {
    if (data) document.title = `${data.profile.name} · Wi`;
  }, [data]);

  return (
    <div className="flex min-h-dvh w-full flex-col bg-surface-page text-ink">
      <div className="lg:hidden"><TopBar /></div>
      {missing ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center">
          <p className="m-0 text-[17px] font-semibold">This profile isn&apos;t available</p>
          <p className="m-0 text-[14px] text-text-secondary">The link may be wrong, or the expert isn&apos;t taking people yet.</p>
          <a href="/" className="mt-2 text-[14px] font-medium text-brand-blue no-underline">Go to Wi</a>
        </div>
      ) : !data ? (
        <div className="flex flex-1 items-center justify-center"><Spinner size={24} className="text-text-muted" /></div>
      ) : (
        <ExpertPage id={data.id} address={data.slug || id} data={data} />
      )}
    </div>
  );
}

function TopBar() {
  return (
    <header className="sticky top-0 z-10 border-b border-border-subtle bg-surface-card/90 backdrop-blur">
      <div className="mx-auto flex h-14 w-full max-w-[1080px] items-center gap-2 px-4 sm:px-6">
        <a href="/" className="flex items-center gap-2 text-ink no-underline">
          <Logo size={22} />
          <span className="text-[15px] font-semibold tracking-[-0.01em]">Wi</span>
        </a>
        <span className="flex-1" />
        <a href="/" className="text-[13.5px] font-medium text-text-secondary no-underline hover:text-ink">Ask Wi anything</a>
      </div>
    </header>
  );
}
