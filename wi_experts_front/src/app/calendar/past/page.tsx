"use client";
// Past consultations (N06): everything that already happened, plus the
// canceled ones, newest first. 20 per page, "Load more" appends.
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { AppShell } from "@/components/app/AppShell";
import {
  AgendaRow,
  Button,
  Callout,
  ScreenHeader,
  Spinner,
} from "@/components/ui";
import { useExpertAreaGuard } from "@/lib/expert/use-guard";
import { formatDuration } from "@/lib/onboarding/pricing";
import { dateKey, monthDay } from "@/lib/calendar/format";
import { loadPast, useCalendar } from "@/lib/calendar/store";

export default function PastConsultations() {
  const router = useRouter();
  const expert = useExpertAreaGuard();
  const enabled = expert.expert?.features.calendar ?? false;
  const state = useCalendar();

  useEffect(() => {
    if (enabled) void loadPast(true);
  }, [enabled]);

  return (
    <AppShell
      title="Past consultations"
      active="calendar"
      expertOnly
      header={
        <ScreenHeader
          label="Past consultations"
          logo={false}
          onBack={() => router.push("/calendar")}
          backLabel="Back to Calendar"
        />
      }
    >
      {expert.status === "loading" ? (
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      ) : !enabled ? (
        <Callout variant="consent">Calendar isn&apos;t available yet.</Callout>
      ) : state.pastStatus === "loading" && state.past.length === 0 ? (
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      ) : state.pastStatus === "error" && state.past.length === 0 ? (
        <div className="flex flex-col gap-3">
          <Callout variant="consent">{state.error ?? "We couldn't load your past consultations."}</Callout>
          <Button variant="secondary" onClick={() => void loadPast(true)}>Try again</Button>
        </div>
      ) : state.past.length === 0 ? (
        <p className="body m-0 text-text-secondary">No past consultations yet.</p>
      ) : (
        <>
          <div className="flex flex-col gap-2">
            {state.past.map((consultation) => (
              <AgendaRow
                key={consultation.id}
                time={monthDay(dateKey(consultation.starts_at, consultation.timezone))}
                name={consultation.client_name}
                duration={formatDuration(consultation.duration_minutes)}
                price={consultation.price}
                status={consultation.status === "canceled" ? "canceled" : undefined}
                onOpen={() => router.push(`/consultation?id=${encodeURIComponent(consultation.id)}`)}
              />
            ))}
          </div>
          {state.pastCursor && (
            <Button variant="secondary" onClick={() => void loadPast()} busy={state.pastStatus === "loading"}>
              Load more
            </Button>
          )}
          {state.error && <Callout variant="consent">{state.error}</Callout>}
        </>
      )}
    </AppShell>
  );
}
