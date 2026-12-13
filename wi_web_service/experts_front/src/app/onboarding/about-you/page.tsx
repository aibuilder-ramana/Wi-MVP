"use client";
// "Tell us about you": type or record. Voice needs the voice consent first;
// the transcript lands in the text field so the expert can edit it. Always
// skippable.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  Badge,
  Button,
  Callout,
  Screen,
  ScreenHeader,
  ScreenTitle,
  SparkleIcon,
  Spinner,
  TextArea,
  VoiceInput,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { acceptConsent, setAboutYou, transcribe } from "@/lib/api/expert";
import { pathFor } from "@/lib/expert/routing";
import { setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { progressFor } from "@/lib/onboarding/steps";
import { CONSENT_VERSIONS } from "@/lib/legal/versions";

export default function AboutYou() {
  const state = useStepGuard("about-you");
  const progress = progressFor("about-you", state.expert?.features);
  const router = useRouter();
  const expert = state.expert;
  const [typed, setTyped] = useState<string | null>(null);
  const [usedVoice, setUsedVoice] = useState(false);
  const [recording, setRecording] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  if (state.status === "loading" || !expert) {
    return (
      <Screen header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  const answer = typed ?? expert.about_you?.answer ?? "";
  const ideas = expert.about_you?.ideas ?? [];
  const firstName = expert.identity?.first_name;
  const hasAnswer = answer.trim().length > 0;
  const voiceConsent = expert.consents.find((c) => c.kind === "voice" && c.revoked_at === null);

  async function allowVoice() {
    setBusy(true);
    setError("");
    try {
      const updated = await acceptConsent("voice", CONSENT_VERSIONS.voice);
      setExpert(updated);
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  async function save(skipped: boolean) {
    setBusy(true);
    setError("");
    try {
      const updated = await setAboutYou({
        answer: skipped ? "" : answer.trim(),
        input_mode: skipped ? null : usedVoice ? "voice" : "text",
        skipped,
      });
      setExpert(updated);
      router.replace(pathFor(updated));
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}
      footer={
        <>
          <Button disabled={!hasAnswer || recording || busy} busy={busy && !recording} onClick={() => void save(false)}>
            Continue
          </Button>
          <Button variant="link" disabled={busy || recording} onClick={() => void save(true)}>
            Skip for now
          </Button>
        </>
      }
    >
      {!expert.features?.onboarding_v2 && (
        <div className="-mb-3">
          <Badge variant="optional">Optional</Badge>
        </div>
      )}
      <ScreenTitle
        title={firstName ? `Tell us about you, ${firstName}` : "Tell us about you"}
        intro={
          expert.features?.onboarding_v2
            ? "Tell us about you, and above all: what's your main expertise?"
            : "What do people come to you for? Talk like you would to a friend."
        }
      />

      <div className="flex flex-col gap-3.5 rounded-xl border border-border-info bg-tint-blue-soft p-4">
        {ideas.length > 0 && (
          <div className="flex flex-col gap-1.5 animate-[wiPop_0.4s_ease-out]">
            <p className="type-overline m-0 flex items-center gap-1.5 uppercase text-text-muted">
              <SparkleIcon size={14} className="text-ai-ink" />
              Ideas you can mention
            </p>
            <p className="body m-0 text-ink-strong-blue">{ideas.join(" · ")}</p>
          </div>
        )}

        {voiceConsent ? (
          <VoiceInput
            label="Tap to talk"
            transcribe={async (blob) => {
              const fileName = blob.type.includes("mp4") ? "voice.mp4" : "voice.webm";
              const { text } = await transcribe(blob, fileName);
              return text;
            }}
            onBusyChange={setRecording}
            onText={(text) => {
              setTyped((current) => [(current ?? answer).trim(), text].filter(Boolean).join(" "));
              setUsedVoice(true);
            }}
          />
        ) : (
          <div className="flex flex-col gap-2 rounded-lg border border-border-control bg-surface-card p-3">
            <p className="body m-0 text-ink">Talking is easier? Allow Wi to transcribe your voice.</p>
            <p className="caption m-0 text-text-muted">
              The audio is sent to OpenAI to turn it into text and isn&apos;t stored. Read the{" "}
              <Link href="/legal/voice" className="text-brand-blue underline">
                voice notice
              </Link>
              .
            </p>
            <Button size="compact" variant="secondary" disabled={busy} onClick={() => void allowVoice()}>
              Allow voice
            </Button>
          </div>
        )}

        <TextArea
          label="Tell us about you"
          hideLabel
          placeholder="Or type here…"
          rows={6}
          value={answer}
          onChange={(e) => setTyped(e.target.value)}
        />
      </div>
      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "ai_failed") return "We couldn't understand the recording. Try again.";
    if (error.code === "consent_required") return "Please allow voice transcription first.";
    return error.message;
  }
  return "We couldn't save your answer. Try again.";
}
