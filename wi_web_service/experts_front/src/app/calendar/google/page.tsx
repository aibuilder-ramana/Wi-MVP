"use client";
// Google Calendar (G02): the account Calendar uses, what Wi does with it, and
// connect/disconnect. One account only: the one connected here.
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useRequireSession } from "@/components/app/AppShell";
import {
  AlertTriangleIcon,
  Button,
  CalendarIcon,
  Callout,
  CheckIcon,
  InfoCard,
  Screen,
  ScreenHeader,
  ScreenTitle,
  Spinner,
} from "@/components/ui";
import { useExpertAreaGuard } from "@/lib/expert/use-guard";
import { disconnectGoogle, loadCalendar, useCalendar } from "@/lib/calendar/store";

const CONNECT_PATH = "/api/me/expert/calendar/google/connect";

export default function GoogleCalendar() {
  const router = useRouter();
  const session = useRequireSession();
  const expert = useExpertAreaGuard();
  const enabled = expert.expert?.features.calendar ?? false;
  const googleEnabled = expert.expert?.features.google_calendar ?? false;
  const state = useCalendar();
  const calendar = state.calendar;

  useEffect(() => {
    if (enabled && googleEnabled) void loadCalendar();
  }, [enabled, googleEnabled]);

  const back = () => router.push("/calendar");
  const header = <ScreenHeader label="Google Calendar" logo={false} onBack={back} backLabel="Back to Calendar" />;

  if (session.status !== "ready" || expert.status === "loading" || (state.calendarStatus === "loading" && !calendar)) {
    return (
      <Screen header={header}>
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  if (!enabled) {
    return (
      <Screen header={header}>
        <Callout variant="consent">Calendar isn&apos;t available yet.</Callout>
      </Screen>
    );
  }

  if (!googleEnabled) {
    return (
      <Screen header={header}>
        <Callout variant="consent">Google Calendar isn&apos;t available yet.</Callout>
      </Screen>
    );
  }

  if (!calendar) {
    return (
      <Screen header={header}>
        {state.calendarStatus === "error" ? (
          <>
            <Callout variant="consent">{state.error ?? "We couldn't load Google Calendar."}</Callout>
            <Button variant="secondary" onClick={() => void loadCalendar()}>Try again</Button>
          </>
        ) : (
          <div className="flex flex-1 items-center justify-center py-10">
            <Spinner size={24} className="text-brand-blue" />
          </div>
        )}
      </Screen>
    );
  }

  const google = calendar.google;
  return (
    <Screen header={header}>
      <ScreenTitle
        title="Google Calendar"
        intro="Wi skips the times you're busy and adds each consultation to your Google Calendar."
      />
      {google.error && (
        <div
          role="alert"
          className="callout-text flex items-start gap-2.5 rounded-lg bg-warning-tint p-3.5 text-warning-ink"
        >
          <AlertTriangleIcon size={18} className="mt-px shrink-0" />
          <div>We couldn&apos;t check your Google Calendar. Reconnect to fix it.</div>
        </div>
      )}
      {google.connected ? (
        <>
          <InfoCard icon={<CalendarIcon size={18} />} title="Connected">
            {google.email ?? "Google Calendar"}
          </InfoCard>
          <Button variant="secondary" onClick={() => void disconnectGoogle()} busy={state.saving} className="lg:w-auto lg:min-w-[168px] lg:self-start">
            Disconnect
          </Button>
          <p className="caption m-0 text-text-secondary">
            Disconnecting stops reading your busy times and writing new consultations. Events already in your
            calendar stay there.
          </p>
        </>
      ) : (
        <>
          <p className="body m-0 text-text-secondary">
            Wi reads when you&apos;re busy so it doesn&apos;t offer those times, and adds each consultation to your
            calendar with a Google Meet link (and removes it if you cancel). Wi doesn&apos;t keep your events&apos;
            details or change anything else in your calendar.
          </p>
          <Button
            icon={<CalendarIcon />}
            className="lg:w-auto lg:min-w-[168px] lg:self-start"
            // A backend route that redirects to Google: a full navigation is the point.
            // eslint-disable-next-line @next/next/no-location-assign-relative-destination
            onClick={() => window.location.assign(CONNECT_PATH)}
          >
            Connect Google Calendar
          </Button>
        </>
      )}
      {state.error && <p className="caption m-0 text-danger-text">{state.error}</p>}
      {google.connected && (
        <p className="caption m-0 flex items-center gap-1.5 font-semibold text-success-ink">
          <CheckIcon size={16} /> Only this account is used for Calendar.
        </p>
      )}
    </Screen>
  );
}
