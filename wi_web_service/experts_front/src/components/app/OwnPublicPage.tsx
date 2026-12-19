"use client";
// Profile = the expert's public page (owner, 2026-12-19: "the profile page of the expert
// should be the same as the expert's public page"). A thin bar above it holds the edit
// links; calendar alerts stay on top. If the page can't be shown (not public yet, chats
// off, or an error), the caller shows the old dashboard instead.
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { CalendarAlerts } from "@/components/availability/CalendarAlerts";
import { type PublicExpert } from "@/components/public/DesktopProfile";
import { ExpertPage } from "@/components/public/ExpertPage";
import { Spinner } from "@/components/ui";
import { apiFetch } from "@/lib/api/client";
import type { ExpertOut } from "@/lib/api/types";

export function useOwnPublicPage(expertId: string | undefined): { data: PublicExpert | null; failed: boolean } {
  const [data, setData] = useState<PublicExpert | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!expertId) return;
    apiFetch<PublicExpert>(`/api/public/experts/${encodeURIComponent(expertId)}`).then(setData, () => setFailed(true));
  }, [expertId]);
  return { data, failed };
}

export function OwnPublicPage({ expert, data }: { expert: ExpertOut; data: PublicExpert | null }) {
  const [copied, setCopied] = useState(false);
  if (!data) {
    return <div className="flex flex-1 items-center justify-center py-24"><Spinner size={24} className="text-brand-blue" /></div>;
  }
  const url = data.public_url || `${window.location.origin}/experts/p/${data.slug || data.id}`;
  const copy = async () => {
    try { await navigator.clipboard.writeText(url); setCopied(true); window.setTimeout(() => setCopied(false), 1800); }
    catch { /* the page address is shown under View page */ }
  };
  return (
    <div className="mx-auto flex w-full max-w-[1120px] flex-col gap-6">
      {expert.features.calendar && <CalendarAlerts />}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl border border-border-subtle bg-surface-card px-5 py-3.5">
        <p className="m-0 mr-auto text-[14px] text-text-secondary">Your public page, as visitors see it.</p>
        <nav className="flex flex-wrap items-center gap-2">
          <Chip href="/profile/edit">Edit profile</Chip>
          <Chip href="/prices">Prices</Chip>
          {expert.features.calendar && <Chip href="/calendar/availability">Hours</Chip>}
          <button type="button" onClick={() => void copy()}
                  className="h-9 rounded-full border border-border-control bg-surface-card px-4 text-[13.5px] font-semibold text-ink hover:bg-surface-subtle">
            {copied ? "Link copied" : "Copy link"}
          </button>
          <a href={url} target="_blank" rel="noopener"
             className="inline-flex h-9 items-center rounded-full bg-brand-blue px-4 text-[13.5px] font-semibold text-white no-underline hover:opacity-90">
            View page
          </a>
        </nav>
      </div>
      <ExpertPage embedded id={data.id} address={data.slug || data.id} data={data} />
    </div>
  );
}

function Chip({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href}
          className="inline-flex h-9 items-center rounded-full border border-border-control bg-surface-card px-4 text-[13.5px] font-semibold text-ink no-underline hover:bg-surface-subtle">
      {children}
    </Link>
  );
}
