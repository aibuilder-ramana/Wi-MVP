"use client";
// design-system/components/VoiceInput/README.md
// "Tap to talk": a button that turns into a WhatsApp-style recorder while the
// mic is live — red dot + timer, a waveform running right to left, and
// discard · pause · done. It stops by itself after a few seconds of silence.
// The transcript is handed back (onText) to be written into a TextArea, where
// the person can edit it.
import { useEffect, useMemo, useRef, useState } from "react";
import { useVoiceRecorder } from "@/lib/voice/use-voice-recorder";
import { CheckIcon, MicIcon, PauseIcon, TrashIcon } from "./icons";
import { Spinner } from "./Spinner";
import { cn } from "./cn";

/** 2px bars + 1px gap = 3px per bar; the count follows the track width. */
const BAR_PITCH = 3;
/** Track height in px (h-7); bar heights are computed from it. */
const TRACK_H = 28;
const BAR_MIN_H = 2;

function clock(ms: number) {
  const s = Math.floor(ms / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

type VoiceInputProps = {
  /** Idle button label: "Tap to talk". */
  label: string;
  /** Sends the audio to speech-to-text and returns the text. */
  transcribe: (audio: Blob) => Promise<string>;
  onText: (text: string) => void;
  /** Lets the parent lock other inputs while recording/transcribing. */
  onBusyChange?: (busy: boolean) => void;
};

export function VoiceInput({ label, transcribe, onText, onBusyChange }: VoiceInputProps) {
  const [transcribing, setTranscribing] = useState(false);
  const [error, setError] = useState("");
  const rec = useVoiceRecorder(async (audio) => {
    setTranscribing(true);
    setError("");
    try {
      onText(await transcribe(audio));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setTranscribing(false);
    }
  });

  const live = rec.state !== "idle";
  const busy = live || transcribing;
  useEffect(() => onBusyChange?.(busy), [busy, onBusyChange]);

  const problem =
    rec.problem === "denied"
      ? "Microphone blocked. Allow it in your browser settings, or type instead."
      : rec.problem === "unsupported"
        ? "This browser can't record audio. Type instead."
        : rec.problem === "silent"
          ? "We didn't hear anything. Try again, closer to the mic."
          : "";
  const shownError = error || problem;

  if (transcribing) {
    return (
      <div
        aria-live="polite"
        className="flex h-button items-center justify-center gap-2 rounded-lg border border-border-control bg-surface-card text-ink"
      >
        <Spinner size={18} className="text-brand-blue" />
        <span className="label">Writing down what you said…</span>
      </div>
    );
  }

  if (!live) {
    return (
      <div className="flex flex-col gap-2">
        <button
          type="button"
          onClick={() => {
            setError("");
            void rec.start();
          }}
          className="flex h-button w-full items-center justify-center gap-2 rounded-lg border-emphasis border-brand-blue bg-surface-card text-brand-blue transition-colors hover:bg-tint-selected"
        >
          <MicIcon size={20} />
          <span className="button">{label}</span>
        </button>
        {shownError && (
          <p role="alert" className="error-text m-0 text-danger-text">
            {shownError}
          </p>
        )}
      </div>
    );
  }

  const paused = rec.state === "paused";
  const hint = paused
    ? "Paused. Tap the mic to go on."
    : rec.noSound
      ? "We can't hear you. Check your microphone."
      : "It stops by itself when you stop talking.";

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border-control bg-surface-card p-3 animate-[wiPop_0.25s_ease-out]">
      {/* Row 1: red dot + timer · waveform */}
      <div className="flex items-center gap-3">
        <span className="flex w-14 shrink-0 items-center gap-2">
          <span
            className={cn("size-2 shrink-0 rounded-full bg-danger", !paused && "animate-pulse")}
            aria-hidden="true"
          />
          <span className="label text-text-secondary tabular-nums">{clock(rec.elapsedMs)}</span>
        </span>
        <Waveform levels={rec.levels} paused={paused} />
      </div>

      {/* Row 2: discard · pause/resume · done */}
      <div className="flex items-center justify-between">
        <button
          type="button"
          onClick={rec.cancel}
          aria-label="Discard recording"
          className="inline-flex min-h-touch min-w-touch items-center justify-center rounded-md text-text-secondary hover:bg-disabled-fill hover:text-danger-text"
        >
          <TrashIcon size={20} />
        </button>

        <button
          type="button"
          onClick={paused ? rec.resume : rec.pause}
          aria-label={paused ? "Resume recording" : "Pause recording"}
          className="relative inline-flex size-13 items-center justify-center rounded-full bg-danger text-white"
        >
          {!paused && (
            <span
              aria-hidden="true"
              className="absolute inset-0 rounded-full bg-danger animate-[wiPulse_1.6s_ease-out_infinite]"
            />
          )}
          <span className="relative">{paused ? <MicIcon size={22} /> : <PauseIcon size={22} />}</span>
        </button>

        <button
          type="button"
          onClick={rec.finish}
          aria-label="Done, write it down"
          className="inline-flex size-11 items-center justify-center rounded-full bg-brand-blue text-white"
        >
          <CheckIcon size={22} strokeWidth={2.5} />
        </button>
      </div>

      <p aria-live="polite" className={cn("caption m-0 text-center", rec.noSound ? "text-danger-text" : "text-text-muted")}>
        {hint}
      </p>
    </div>
  );
}

/**
 * Recording: a tape running right to left — the newest sample pinned to the
 * right edge, older ones shifting left, nothing drawn where there's no audio
 * yet. Paused: the same bars, frozen and greyed.
 */
function Waveform({ levels, paused }: { levels: number[]; paused: boolean }) {
  const trackRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const el = trackRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const slots = width > 0 ? Math.max(8, Math.floor(width / BAR_PITCH)) : 0;
  const bars = useMemo(() => (slots ? levels.slice(-slots) : []), [levels, slots]);

  return (
    <div
      ref={trackRef}
      role="img"
      aria-label={paused ? "Recording paused" : "Recording"}
      className="flex h-7 min-w-0 flex-1 items-center justify-end gap-px overflow-hidden"
    >
      {bars.map((level, i) => (
        <span
          key={i}
          className={cn("w-0.5 shrink-0 rounded-full", paused ? "bg-text-muted" : "bg-brand-blue")}
          style={{ height: BAR_MIN_H + level * (TRACK_H - BAR_MIN_H) }}
        />
      ))}
    </div>
  );
}
