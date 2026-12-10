"use client";
// The Calendar tab's day-1 screen (N02), static until N06 replaces it with the
// real Calendar: availability and consultations come in block B.
import { AppShell } from "@/components/app/AppShell";
import { Button, CalendarIcon, Callout, ScreenTitle, Spinner } from "@/components/ui";
import { useExpertAreaGuard } from "@/lib/expert/use-guard";

export default function Calendar() {
  const state = useExpertAreaGuard();
  const enabled = state.expert?.features.calendar ?? false;

  return (
    <AppShell title="Calendar" active="calendar" expertOnly>
      {state.status === "loading" ? (
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      ) : !enabled ? (
        <Callout variant="consent">Calendar isn&apos;t available yet.</Callout>
      ) : (
        <>
          <ScreenTitle
            title="Your consultations"
            intro="Set when you take consultations, and Wi will only offer those times."
          />
          <Button disabled hint="Coming soon">
            Set your availability
          </Button>
          <div className="flex flex-col gap-2">
            <Button variant="secondary" icon={<CalendarIcon />} disabled>
              Connect Google Calendar
            </Button>
            <p className="caption m-0 text-text-secondary">
              Wi skips the times you&apos;re busy and adds each consultation to your calendar.
            </p>
          </div>
        </>
      )}
    </AppShell>
  );
}
