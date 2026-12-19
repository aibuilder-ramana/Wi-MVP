"use client";
// Availability (N06): the days, hours, daily cap, notice and days off Wi uses
// to offer consultation times. The saved zone is the expert's current one.
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useSession } from "@/lib/chats/session";
import { AvailabilitySetup } from "@/components/availability/AvailabilitySetup";
import { getSetup, type Setup } from "@/lib/availability/api";
import {
  Button,
  Callout,
  ChoiceChips,
  DayChips,
  Screen,
  ScreenHeader,
  ScreenTitle,
  Sheet,
  Spinner,
  TextAction,
  TextField,
  TimeRangeField,
  type Weekday,
} from "@/components/ui";
import { useExpert } from "@/lib/expert/store";
import { addTimeOff, deleteTimeOff, loadAvailability, saveAvailability, useCalendar } from "@/lib/calendar/store";
import { timeOffLabel } from "@/lib/calendar/format";
import type { AvailabilityResponse } from "@/lib/calendar/types";

const NOTICE_OPTIONS = [
  { value: "120", label: "2 h" },
  { value: "720", label: "12 h" },
  { value: "1440", label: "24 h" },
  { value: "2880", label: "48 h" },
] as const;

const daysFromMask = (mask: number): Weekday[] =>
  ([1, 2, 3, 4, 5, 6, 7] as Weekday[]).filter((day) => mask & (1 << (day - 1)));

const maskFromDays = (days: Weekday[]): number => days.reduce((mask, day) => mask | (1 << (day - 1)), 0);

/** The new screen for experts who have it (the API says), else the single-range form. */
export default function AvailabilityPage() {
  const session = useSession();
  const [setup, setSetup] = useState<Setup | null | "old">(null);

  useEffect(() => {
    if (session.status !== "ready") return;
    getSetup().then(setSetup).catch(() => setSetup("old"));
  }, [session.status]);

  if (setup === null) {
    return (
      <Screen header={<ScreenHeader label="Availability" logo={false} />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }
  return setup === "old" ? <Availability /> : <AvailabilitySetup initial={setup} />;
}

function Availability() {
  const router = useRouter();
  const session = useSession();
  const expert = useExpert();
  const enabled = expert.expert?.features.calendar ?? false;
  const state = useCalendar();

  useEffect(() => {
    if (enabled) void loadAvailability();
  }, [enabled]);

  const back = () => router.push("/calendar");

  if (session.status !== "ready") {
    return (
      <Screen header={<ScreenHeader label="Availability" logo={false} />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  if (expert.status === "loading") {
    return (
      <Screen header={<ScreenHeader label="Availability" logo={false} onBack={back} />}>
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  if (!enabled) {
    return (
      <Screen header={<ScreenHeader label="Availability" logo={false} onBack={back} />}>
        <Callout variant="consent">Calendar isn&apos;t available yet.</Callout>
      </Screen>
    );
  }

  if (state.availabilityStatus === "loading" && !state.availability) {
    return (
      <Screen header={<ScreenHeader label="Availability" logo={false} onBack={back} backLabel="Back to Calendar" />}>
        <div className="flex flex-1 items-center justify-center py-10">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  if (!state.availability) {
    return (
      <Screen header={<ScreenHeader label="Availability" logo={false} onBack={back} backLabel="Back to Calendar" />}>
        <Callout variant="consent">{state.error ?? "We couldn't load your availability."}</Callout>
        <Button variant="secondary" onClick={() => void loadAvailability()}>Try again</Button>
      </Screen>
    );
  }

  return <AvailabilityForm initial={state.availability} onBack={back} />;
}

function AvailabilityForm({ initial, onBack }: { initial: AvailabilityResponse; onBack: () => void }) {
  const state = useCalendar();
  const saved = initial.availability;
  const [days, setDays] = useState<Weekday[]>(saved ? daysFromMask(saved.weekdays) : [1, 2, 3, 4, 5]);
  const [startMinute, setStartMinute] = useState(saved?.start_minute ?? 9 * 60);
  const [endMinute, setEndMinute] = useState(saved?.end_minute ?? 18 * 60);
  const [maxPerDay, setMaxPerDay] = useState(saved?.max_per_day ?? 5);
  const [notice, setNotice] = useState(String(saved?.min_notice_minutes ?? 720));
  const [addOpen, setAddOpen] = useState(false);
  const [newStart, setNewStart] = useState("");
  const [newEnd, setNewEnd] = useState("");
  const [addError, setAddError] = useState("");

  const timeOff = state.availability?.time_off ?? initial.time_off;
  // The hours are in this device's zone (D40): saving sends it, and it is the one shown until something is saved.
  const deviceZone = Intl.DateTimeFormat().resolvedOptions().timeZone || undefined;
  const timezone =
    state.availability?.availability?.timezone ?? initial.availability?.timezone ?? deviceZone ?? initial.timezone;

  async function save() {
    await saveAvailability({
      weekdays: maskFromDays(days),
      start_minute: startMinute,
      end_minute: endMinute,
      max_per_day: maxPerDay,
      min_notice_minutes: Number(notice),
      timezone: deviceZone,
    });
  }

  async function addDaysOff() {
    if (!newStart || !newEnd) {
      setAddError("Choose both dates.");
      return;
    }
    if (newStart > newEnd) {
      setAddError("The first date must be before the second.");
      return;
    }
    setAddError("");
    const ok = await addTimeOff({ starts_on: newStart, ends_on: newEnd });
    if (ok) {
      setAddOpen(false);
      setNewStart("");
      setNewEnd("");
    } else {
      setAddError(state.error ?? "We couldn't add those dates.");
    }
  }

  return (
    <Screen
      header={
        <ScreenHeader
          label="Availability"
          logo={false}
          onBack={onBack}
          backLabel="Back to Calendar"
        />
      }
      footer={
        <Button
          onClick={() => void save()}
          busy={state.saving}
          disabled={days.length === 0}
          hint={days.length === 0 ? "Choose at least one day." : undefined}
        >
          Save
        </Button>
      }
    >
      <ScreenTitle title="Your availability" intro="Wi will only offer the times you set here." />

      <section className="flex flex-col gap-2">
        <h2 className="label m-0 text-ink">Days</h2>
        <DayChips value={days} onChange={setDays} />
      </section>

      <section className="flex flex-col gap-2">
        <h2 className="label m-0 text-ink">Hours</h2>
        <TimeRangeField
          startMinute={startMinute}
          endMinute={endMinute}
          onChange={(start, end) => {
            setStartMinute(start);
            setEndMinute(end);
          }}
        />
        <p className="caption m-0 text-text-muted">Times in {timezone}</p>
      </section>

      <TextField
        label="Up to N consultations a day"
        type="number"
        min={1}
        max={10}
        value={maxPerDay}
        onChange={(event) => setMaxPerDay(Math.max(1, Math.min(10, Number(event.target.value) || 1)))}
      />

      <section className="flex flex-col gap-2">
        <h2 className="label m-0 text-ink">Minimum notice</h2>
        <ChoiceChips
          label="Minimum notice"
          options={NOTICE_OPTIONS.map((option) => ({ ...option }))}
          value={notice}
          onChange={setNotice}
        />
      </section>

      <section className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-3">
          <h2 className="label m-0 text-ink">Days off</h2>
          <TextAction onClick={() => setAddOpen(true)}>Add days off</TextAction>
        </div>
        {timeOff.length === 0 ? (
          <p className="caption m-0 text-text-muted">No days off yet.</p>
        ) : (
          <div className="flex flex-col gap-2">
            {timeOff.map((row) => (
              <div key={row.id} className="flex min-h-touch items-center justify-between gap-3 rounded-xl border border-border-subtle bg-surface-card px-4">
                <span className="label text-ink">{timeOffLabel(row.starts_on, row.ends_on)}</span>
                <TextAction onClick={() => void deleteTimeOff(row.id)}>Remove</TextAction>
              </div>
            ))}
          </div>
        )}
      </section>

      {state.savedNotice && <Callout variant="info">{state.savedNotice}</Callout>}
      {state.error && <Callout variant="consent">{state.error}</Callout>}

      {addOpen && (
        <Sheet open onClose={() => setAddOpen(false)} title="Add days off">
          <div className="flex flex-col gap-4">
            <TextField
              label="From"
              type="date"
              value={newStart}
              onChange={(event) => setNewStart(event.target.value)}
            />
            <TextField
              label="To"
              type="date"
              value={newEnd}
              onChange={(event) => setNewEnd(event.target.value)}
            />
            {addError && <Callout variant="consent">{addError}</Callout>}
            <Button onClick={() => void addDaysOff()} busy={state.saving}>Add days off</Button>
          </div>
        </Sheet>
      )}
    </Screen>
  );
}
