"use client";
// Profile = the expert's public page (owner, 2026-12-19: "the profile page of the expert
// should be the same as the expert's public page"), with a small pencil on each section
// they can change (EditButton); calendar alerts stay on top. If the page can't be shown (not public yet, chats
// off, or an error), the caller shows the old dashboard instead.
import { useEffect, useState } from "react";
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
  if (!data) {
    return <div className="flex flex-1 items-center justify-center py-24"><Spinner size={24} className="text-brand-blue" /></div>;
  }
  return (
    <div className="mx-auto flex w-full max-w-[1120px] flex-col gap-6">
      {expert.features.calendar && <CalendarAlerts />}
      <ExpertPage embedded id={data.id} address={data.slug || data.id} data={data} />
    </div>
  );
}
