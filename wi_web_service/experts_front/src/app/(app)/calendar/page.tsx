"use client";
// The Calendar tab (N06): the expert's 1:1 consultations and availability.
// Four states: day 1, no availability with consultations, availability
// without consultations, and consultations (next, week, agenda).
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { AppShell } from "@/components/app/AppShell";
import { CalendarAlerts } from "@/components/availability/CalendarAlerts";
import {
  AgendaRow,
  AlertTriangleIcon,
  Button,
  CalendarIcon,
  Callout,
  CheckIcon,
  ClockIcon,
  NextConsultationCard,
  ScreenTitle,
  Spinner,
  WeekStrip,
} from "@/components/ui";
import { appPath } from "@/lib/api/client";
import type { MenuItem } from "@/components/ui";
import { useExpert } from "@/lib/expert/store";
import { formatDuration } from "@/lib/onboarding/pricing";
import { loadCalendar, useCalendar } from "@/lib/calendar/store";
import { useJoin } from "@/lib/calendar/use-join";
import {
  addDays,
  dayHeading,
  formatTime,
  nextOverline,
  scheduleLine,
  todayKey,
  weekOf,
} from "@/lib/calendar/format";

export default function Calendar() {
  const router = useRouter();
  const expert = useExpert();
  const enabled = expert.expert?.features.calendar ?? false;
  const googleEnabled = expert.expert?.features.google_calendar ?? false;
  const state = useCalendar();
  const calendar = state.calendar;
  const [selected, setSelected] = useState<string | null>(null);
  const [googleNotice, setGoogleNotice] = useState<"connected" | "error" | "cancelled" | "account" | "permission" | null>(null);
  const handledQuery = useRef(false);

  useEffect(() => {
    if (enabled) void loadCalendar();
  }, [enabled]);

  useEffect(() => {
    if (handledQuery.current) return;
    handledQuery.current = true;
    const result = new URLSearchParams(window.location.search).get("google");
    if (result !== "connected" && result !== "error" && result !== "cancelled" && result !== "account" && result !== "permission") return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reading the OAuth result from the URL once, on mount
    setGoogleNotice(result);
    if (result === "connected") void loadCalendar();
    window.history.replaceState(null, "", appPath("/calendar"));
  }, []);

  const activeDate = selected ?? (calendar ? todayKey(calendar.timezone) : null);
  const weekStart = activeDate ? weekOf(activeDate)[0].date : undefined;
  useEffect(() => {
    if (!enabled) return;
    const refresh = () => {
      if (weekStart) void loadCalendar(weekStart);
    };
    window.addEventListener("wi:consultation-changed", refresh);
    return () => window.removeEventListener("wi:consultation-changed", refresh);
  }, [enabled, weekStart]);

  const open = (id: string) => router.push(`/consultation?id=${encodeURIComponent(id)}`);

  const menuItems: MenuItem[] = enabled
    ? [
        ...(googleEnabled
          ? [{ id: "google", label: "Google Calendar", icon: <CalendarIcon />, onSelect: () => router.push("/calendar/google") }]
          : []),
        { id: "availability", label: "Availability", icon: <ClockIcon />, onSelect: () => router.push("/calendar/availability") },
        { id: "consultations", label: "Your consultations", icon: <CalendarIcon />, onSelect: () => router.push("/prices") },
        { id: "past", label: "Past consultations", icon: <CalendarIcon />, onSelect: () => router.push("/calendar/past") },
      ]
    : [];

  return (
    <AppShell title="Calendar" active="calendar" expertOnly menuItems={menuItems}>
      <CalendarAlerts />
      {expert.status === "loading" ? (
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      ) : !enabled ? (
        <Callout variant="consent">Calendar isn&apos;t available yet.</Callout>
      ) : state.calendarStatus === "loading" && !calendar ? (
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      ) : state.calendarStatus === "error" && !calendar ? (
        <div className="flex flex-col gap-3">
          <Callout variant="consent">{state.error ?? "We couldn't load your calendar."}</Callout>
          <Button variant="secondary" onClick={() => void loadCalendar(weekStart)}>Try again</Button>
        </div>
      ) : calendar ? (
        <>
          {googleNotice === "connected" && (
            <p className="caption m-0 flex items-center gap-1.5 font-semibold text-success-ink">
              <CheckIcon size={16} /> Google Calendar connected.
            </p>
          )}
          {googleNotice === "cancelled" && (
            <p className="caption m-0 text-text-muted">Google Calendar wasn&apos;t connected.</p>
          )}
          {googleNotice === "permission" && (
            <p className="caption m-0 text-danger-text">To manage bookings, allow Wi to view and change Google Calendar events.</p>
          )}
          {googleNotice === "account" && (
            <p className="caption m-0 text-danger-text">Choose your connected Google account or disconnect it in Wi Connectors first.</p>
          )}
          {googleNotice === "error" && (
            <p className="caption m-0 text-danger-text">
              Google Calendar didn&apos;t connect. Please try again.
            </p>
          )}
          {calendar.google.error && (
            <div
              role="alert"
              className="callout-text flex items-start gap-2.5 rounded-lg bg-warning-tint p-3.5 text-warning-ink"
            >
              <AlertTriangleIcon size={18} className="mt-px shrink-0" />
              <div>
                We couldn&apos;t check your Google Calendar.{" "}
                {calendar.google.error === "reconnect" ? (
                <button
                  type="button"
                  onClick={() => router.push("/calendar/google")}
                  className="font-semibold underline underline-offset-2"
                >
                  Reconnect
                </button>
                ) : "Please try again in a moment."}
              </div>
            </div>
          )}
          <CalendarBody
            calendar={calendar}
            googleEnabled={googleEnabled}
            // A backend page, not a Next route: a full navigation is the point.
            // eslint-disable-next-line @next/next/no-location-assign-relative-destination
            onConnectGoogle={() => window.location.assign("/experts/calendar/google/connect")}
            onManageGoogle={() => router.push("/calendar/google")}
            selected={activeDate ?? todayKey(calendar.timezone)}
            onSelect={(date) => {
              setSelected(date);
              document.getElementById(`agenda-${date}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
            }}
            onPrev={() => {
              const start = addDays(weekStart ?? todayKey(calendar.timezone), -7);
              setSelected(start);
              void loadCalendar(start);
            }}
            onNext={() => {
              const start = addDays(weekStart ?? todayKey(calendar.timezone), 7);
              setSelected(start);
              void loadCalendar(start);
            }}
            onOpen={open}
            onAvailability={() => router.push("/calendar/availability")}
          />
        </>
      ) : null}
    </AppShell>
  );
}

function CalendarBody({
  calendar,
  googleEnabled,
  onConnectGoogle,
  onManageGoogle,
  selected,
  onSelect,
  onPrev,
  onNext,
  onOpen,
  onAvailability,
}: {
  calendar: NonNullable<ReturnType<typeof useCalendar>["calendar"]>;
  googleEnabled: boolean;
  onConnectGoogle: () => void;
  onManageGoogle: () => void;
  selected: string;
  onSelect: (date: string) => void;
  onPrev: () => void;
  onNext: () => void;
  onOpen: (id: string) => void;
  onAvailability: () => void;
}) {
  const timezone = calendar.timezone;
  const availability = calendar.availability;
  const next = calendar.next;
  const nextJoin = useJoin(next?.chat_id ?? null, next?.id ?? null, next?.join ?? null);
  const hasConsultations = calendar.days.length > 0 || next !== null;
  const week = weekOf(selected).map((day) => ({
    ...day,
    today: day.date === todayKey(timezone),
    hasConsultations: calendar.days.some((item) => item.date === day.date),
  }));

  if (!availability && !hasConsultations) {
    return (
      <>
        <ScreenTitle
          title="Your consultations"
          intro="Set when you take consultations, and Wi will only offer those times."
        />
        <Button onClick={onAvailability}>Set your availability</Button>
        {googleEnabled && (
          <div className="flex flex-col gap-2">
            {calendar.google.connected ? (
              <button
                type="button"
                onClick={onManageGoogle}
                className="caption m-0 flex items-center gap-1.5 text-left font-semibold text-success-ink"
              >
                <CheckIcon size={16} /> Google Calendar connected
                {calendar.google.email ? ` · ${calendar.google.email}` : ""}
              </button>
            ) : (
              <>
                <Button variant="secondary" icon={<CalendarIcon />} onClick={onConnectGoogle}>
                  Connect Google Calendar
                </Button>
                <p className="caption m-0 text-text-secondary">
                  Wi skips the times you&apos;re busy and adds each consultation to your calendar.
                </p>
              </>
            )}
          </div>
        )}
      </>
    );
  }

  return (
    <>
      <ScreenTitle title="Your consultations" />
      {!availability && (
        <div className="flex flex-col gap-2">
          <p className="caption m-0 text-text-secondary">
            Set when you take consultations, and Wi will only offer those times.
          </p>
          <Button onClick={onAvailability}>Set your availability</Button>
        </div>
      )}

      {next && (
        <NextConsultationCard
          when={nextOverline(next, timezone, nextJoin)}
          name={next.client_name}
          topic={next.topic ?? ""}
          avatarSrc={next.client_avatar.url ?? undefined}
          duration={formatDuration(next.duration_minutes)}
          price={next.price}
          onOpen={() => onOpen(next.id)}
          join={nextJoin ? { state: nextJoin.state, meetUrl: nextJoin.meet_url } : null}
        />
      )}

      {availability && !hasConsultations ? (
        <>
          <p className="body m-0 text-text-secondary">
            No consultations yet. When someone books, it shows up here.
          </p>
          <button
            type="button"
            onClick={onAvailability}
            className="flex min-h-touch items-center justify-between gap-3 rounded-xl border border-border-subtle bg-surface-card px-4 py-3 text-left focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-blue"
          >
            <span className="flex min-w-0 flex-col gap-0.5">
              <span className="label text-ink">Your availability</span>
              <span className="caption text-text-secondary">{scheduleLine(availability)}</span>
            </span>
            <CalendarIcon className="shrink-0 text-brand-blue" />
          </button>
        </>
      ) : (
        hasConsultations && (
          <>
            <WeekStrip days={week} selected={selected} onSelect={onSelect} onPrev={onPrev} onNext={onNext} />
            <div className="flex flex-col gap-5">
              {calendar.days.map((day) => (
                <section key={day.date} id={`agenda-${day.date}`} className="flex scroll-mt-4 flex-col gap-2">
                  <h2 className="type-overline m-0 text-text-muted">{dayHeading(day.date, timezone)}</h2>
                  <div className="flex flex-col gap-2">
                    {day.consultations.map((consultation) => (
                      <AgendaRow
                        key={consultation.id}
                        time={formatTime(consultation.starts_at, timezone)}
                        name={consultation.client_name}
                        duration={formatDuration(consultation.duration_minutes)}
                        price={consultation.price}
                        status={consultation.status === "canceled"
                          ? "canceled"
                          : consultation.seen_by_expert_at === null ? "new" : undefined}
                        onOpen={() => onOpen(consultation.id)}
                      />
                    ))}
                  </div>
                </section>
              ))}
            </div>
          </>
        )
      )}
    </>
  );
}
