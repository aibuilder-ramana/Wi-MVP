"use client";
// One consultation (N07): the client, the chat, the stage, the simulated
// payment and cancel. Opening it marks it seen, so "New" and the "Needs you"
// reason go away.
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useRequireSession } from "@/components/app/AppShell";
import { ComingSoonTab } from "@/components/app/ComingSoonTab";
import { useChatEvents } from "@/lib/chats/use-events";
import {
  Avatar,
  Badge,
  Button,
  Callout,
  CalendarIcon,
  JoinCard,
  Screen,
  ScreenHeader,
  Sheet,
  Spinner,
  StagePills,
  TextAction,
  TrashIcon,
  type MenuItem,
} from "@/components/ui";
import { useExpertAreaGuard } from "@/lib/expert/use-guard";
import { formatDuration } from "@/lib/onboarding/pricing";
import { cancelWhen, consultationWhen } from "@/lib/calendar/format";
import { cancelConsultation, loadConsultation, useCalendar } from "@/lib/calendar/store";
import { useJoin } from "@/lib/calendar/use-join";

export default function ConsultationPage() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <ConsultationRoute />
    </Suspense>
  );
}

function LoadingScreen() {
  return (
    <Screen header={<ScreenHeader label="Consultation" logo={false} />}>
      <div className="flex flex-1 items-center justify-center py-10">
        <Spinner size={24} className="text-brand-blue" />
      </div>
    </Screen>
  );
}

function ConsultationRoute() {
  const session = useRequireSession();
  const expert = useExpertAreaGuard();
  if (session.status === "ready" && session.isExpert && expert.expert?.features.onboarding_v2) {
    return <ComingSoonTab title="Calendar" active="calendar" icon={<CalendarIcon />} />;
  }
  return <ConsultationBody />;
}

function ConsultationBody() {
  const router = useRouter();
  const session = useRequireSession();
  useChatEvents(session.status === "ready");
  const expert = useExpertAreaGuard();
  const id = useSearchParams().get("id") ?? "";
  const enabled = expert.expert?.features.calendar ?? false;
  const state = useCalendar();
  const consultation = state.consultation?.id === id ? state.consultation : null;
  const join = useJoin(consultation?.chat_id ?? null, consultation?.id ?? null, consultation?.join ?? null);
  const [cancelOpen, setCancelOpen] = useState(false);

  useEffect(() => {
    if (enabled && id) void loadConsultation(id);
  }, [enabled, id]);

  const back = () => router.back();

  if (session.status !== "ready" || expert.status === "loading") return <LoadingScreen />;

  if (!enabled) {
    return (
      <Screen header={<ScreenHeader label="Consultation" logo={false} onBack={back} />}>
        <Callout variant="consent">Calendar isn&apos;t available yet.</Callout>
      </Screen>
    );
  }

  if (!id) {
    return (
      <Screen header={<ScreenHeader label="Consultation" logo={false} onBack={back} />}>
        <Callout variant="consent">We couldn&apos;t find that consultation.</Callout>
      </Screen>
    );
  }

  if (!consultation) {
    if (state.consultationStatus === "error") {
      return (
        <Screen header={<ScreenHeader label="Consultation" logo={false} onBack={back} />}>
          <Callout variant="consent">{state.error ?? "We couldn't find that consultation."}</Callout>
          <Button variant="secondary" onClick={() => void loadConsultation(id)}>Try again</Button>
        </Screen>
      );
    }
    return <LoadingScreen />;
  }

  const cancellable = consultation.status === "booked" && new Date(consultation.ends_at) > new Date();
  const menuItems: MenuItem[] = cancellable
    ? [{
        id: "cancel",
        label: "Cancel consultation",
        icon: <TrashIcon />,
        tone: "danger" as const,
        onSelect: () => setCancelOpen(true),
      }]
    : [];
  const firstName = consultation.client_name.split(" ")[0];
  const chatHref = consultation.chat_id ? `/chat?c=${encodeURIComponent(consultation.chat_id)}` : undefined;

  // The Meet room when there is one (D41); otherwise the chat, as before.
  const upcoming = consultation.stage !== "after" && consultation.status !== "canceled";
  const footer = join ? (
    <JoinCard state={join.state} opensAt={join.opens_at} meetUrl={join.meet_url} />
  ) : !upcoming ? (
    undefined
  ) : chatHref ? (
    <Button href={chatHref}>Open chat</Button>
  ) : undefined;

  async function confirmCancel() {
    const updated = await cancelConsultation(consultation!.id);
    if (updated) setCancelOpen(false);
  }

  return (
    <Screen
      header={
        <ScreenHeader
          label="Consultation"
          logo={false}
          onBack={back}
          menuItems={menuItems}
          menuLabel="Consultation options"
        />
      }
      footer={footer}
    >
      <div className="flex items-center gap-3">
        <Avatar name={consultation.client_name} src={consultation.client_avatar.url ?? undefined} size="list" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <h1 className="h2 m-0 truncate text-ink">{consultation.client_name}</h1>
          <p className="caption m-0 text-text-secondary">
            {consultationWhen(consultation, consultation.timezone)} · {formatDuration(consultation.duration_minutes)}
          </p>
        </div>
        {chatHref && <TextAction onClick={() => router.push(chatHref)}>Open chat</TextAction>}
      </div>

      {consultation.status === "canceled" && (
        <div className="flex">
          <Badge variant="canceled">Canceled</Badge>
        </div>
      )}

      {consultation.status !== "canceled" && <StagePills stage={consultation.stage} />}

      <div className="flex items-center justify-between rounded-xl border border-border-subtle bg-surface-card px-4 py-3">
        <span className="label text-ink">Payment</span>
        <span className="label text-ink">{consultation.price} · simulated</span>
      </div>

      {cancelOpen && (
        <Sheet open onClose={() => setCancelOpen(false)} title="Cancel consultation">
          <div className="flex flex-col gap-4">
            <p className="body m-0 text-text-secondary">
              Cancel your consultation with {firstName} on {cancelWhen(consultation, consultation.timezone)}?
            </p>
            {state.error && <Callout variant="consent">{state.error}</Callout>}
            <Button variant="secondary" onClick={() => setCancelOpen(false)} disabled={state.saving}>
              Keep it
            </Button>
            <Button variant="danger" onClick={() => void confirmCancel()} busy={state.saving}>
              Cancel consultation
            </Button>
          </div>
        </Sheet>
      )}
    </Screen>
  );
}
