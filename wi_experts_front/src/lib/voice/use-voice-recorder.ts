"use client";
// Mic capture for voice answers. Adapted from TheOdooAgent's
// hooks/use-voice-recorder.ts (same 3-state machine and waveform sampling),
// plus what that one left for later: a silence detector that stops the
// recording by itself, and a "we can't hear you" signal.
//
// - MediaRecorder: webm/opus (Chrome, Firefox, Android), mp4 fallback (iOS).
// - Pause uses MediaRecorder's NATIVE pause(), so the final blob is one valid
//   continuous file.
// - `levels` is an append-only history (one 0..1 sample every SAMPLE_MS): the
//   view decides what to draw.
import { useCallback, useEffect, useRef, useState } from "react";

export type RecorderState = "idle" | "recording" | "paused";
/** silent = it stopped without hearing anyone (nothing is sent). */
export type MicProblem = "denied" | "unsupported" | "silent" | null;

/** One amplitude sample every 50 ms: the waveform's speed. */
const SAMPLE_MS = 50;
/** Level (after the sqrt curve below) that counts as someone talking. Room
 *  noise sits around 0.1–0.2; speech is 0.35+. */
const VOICE_LEVEL = 0.3;
/** After they've talked, this much silence ends the recording by itself. */
const SILENCE_STOP_MS = 3_500;
/** Nothing heard for this long from the start: probably a muted mic. */
const NO_SOUND_HINT_MS = 5_000;
/** Hard cap, so a forgotten recording doesn't run forever. */
const MAX_MS = 3 * 60_000;

export function useVoiceRecorder(onAudioReady: (audio: Blob) => void) {
  const [state, setState] = useState<RecorderState>("idle");
  const [problem, setProblem] = useState<MicProblem>(null);
  const [elapsedMs, setElapsedMs] = useState(0);
  const [levels, setLevels] = useState<number[]>([]);
  /** True once we've heard a voice in this recording. */
  const [heardVoice, setHeardVoice] = useState(false);

  const recRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const ctxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const dataRef = useRef(new Uint8Array(0));
  const rafRef = useRef<number | null>(null);
  const segmentStartRef = useRef(0);
  const accumulatedRef = useRef(0);
  const lastSampleRef = useRef(0);
  const heardRef = useRef(false);
  /** Elapsed time (recording time, not wall clock) of the last voiced sample. */
  const lastVoiceAtRef = useRef(0);
  const cancelledRef = useRef(false);
  const onReadyRef = useRef(onAudioReady);

  useEffect(() => {
    onReadyRef.current = onAudioReady;
  }, [onAudioReady]);

  const stopLoop = useCallback(() => {
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    rafRef.current = null;
  }, []);

  const teardown = useCallback(() => {
    stopLoop();
    analyserRef.current = null;
    dataRef.current = new Uint8Array(0);
    ctxRef.current?.close().catch(() => {});
    ctxRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    recRef.current = null;
    chunksRef.current = [];
  }, [stopLoop]);

  const reset = useCallback(() => {
    setState("idle");
    setElapsedMs(0);
    setLevels([]);
    setHeardVoice(false);
    accumulatedRef.current = 0;
    heardRef.current = false;
    lastVoiceAtRef.current = 0;
  }, []);

  /** Stop and hand the audio to onAudioReady. */
  const finish = useCallback(() => {
    const rec = recRef.current;
    if (!rec || rec.state === "inactive") return;
    cancelledRef.current = false;
    rec.stop();
  }, []);

  /** Stop and throw the recording away: onAudioReady never fires. */
  const cancel = useCallback(() => {
    const rec = recRef.current;
    cancelledRef.current = true;
    if (rec && rec.state !== "inactive") {
      rec.stop();
      return;
    }
    teardown();
    reset();
  }, [reset, teardown]);

  /** Clock every frame, waveform + silence detection every SAMPLE_MS. */
  const startLoop = useCallback(() => {
    function step() {
      const now = performance.now();
      const elapsed = accumulatedRef.current + (now - segmentStartRef.current);
      setElapsedMs(elapsed);

      const analyser = analyserRef.current;
      const buf = dataRef.current;
      if (analyser && buf.length > 0 && now - lastSampleRef.current >= SAMPLE_MS) {
        lastSampleRef.current = now;
        analyser.getByteTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i++) {
          const v = (buf[i] - 128) / 128;
          sum += v * v;
        }
        // Speech RMS sits low; a sqrt curve keeps the bars visibly alive.
        const level = Math.min(1, Math.sqrt(Math.sqrt(sum / buf.length)) * 1.7);
        setLevels((prev) => [...prev, level]);

        if (level >= VOICE_LEVEL) {
          lastVoiceAtRef.current = elapsed;
          if (!heardRef.current) {
            heardRef.current = true;
            setHeardVoice(true);
          }
        }
      }

      const silentFor = elapsed - lastVoiceAtRef.current;
      if ((heardRef.current && silentFor >= SILENCE_STOP_MS) || elapsed >= MAX_MS) {
        stopLoop();
        finish();
        return;
      }
      rafRef.current = requestAnimationFrame(step);
    }
    stopLoop();
    rafRef.current = requestAnimationFrame(step);
  }, [finish, stopLoop]);

  const start = useCallback(async () => {
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setProblem("unsupported");
      return;
    }
    if (recRef.current) return;
    setProblem(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
      });
      streamRef.current = stream;

      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : MediaRecorder.isTypeSupported("audio/mp4")
          ? "audio/mp4"
          : "";
      const rec = new MediaRecorder(stream, mimeType ? { mimeType } : {});
      chunksRef.current = [];
      cancelledRef.current = false;

      rec.ondataavailable = (e: BlobEvent) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      rec.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: rec.mimeType || "audio/webm" });
        const cancelled = cancelledRef.current;
        const heard = heardRef.current;
        teardown();
        reset();
        // Accidental taps and silent recordings never reach the AI.
        if (cancelled) return;
        if (heard && blob.size > 1000) onReadyRef.current(blob);
        else setProblem("silent");
      };

      // The analyser only feeds the waveform; never connected to the
      // speakers (that would echo).
      const Ctor =
        window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (Ctor) {
        const ctx = new Ctor();
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 1024;
        analyser.smoothingTimeConstant = 0.6;
        ctx.createMediaStreamSource(stream).connect(analyser);
        ctxRef.current = ctx;
        analyserRef.current = analyser;
        dataRef.current = new Uint8Array(analyser.fftSize);
      }

      recRef.current = rec;
      rec.start();
      reset();
      segmentStartRef.current = performance.now();
      lastSampleRef.current = 0;
      setState("recording");
      startLoop();
    } catch {
      teardown();
      reset();
      setProblem("denied");
    }
  }, [reset, startLoop, teardown]);

  const pause = useCallback(() => {
    const rec = recRef.current;
    if (!rec || rec.state !== "recording") return;
    stopLoop();
    accumulatedRef.current += performance.now() - segmentStartRef.current;
    setElapsedMs(accumulatedRef.current);
    rec.pause();
    setState("paused");
  }, [stopLoop]);

  const resume = useCallback(() => {
    const rec = recRef.current;
    if (!rec || rec.state !== "paused") return;
    rec.resume();
    segmentStartRef.current = performance.now();
    lastSampleRef.current = 0;
    // A pause isn't silence: restart the silence clock from now.
    lastVoiceAtRef.current = accumulatedRef.current;
    setState("recording");
    startLoop();
  }, [startLoop]);

  useEffect(() => {
    return () => {
      // A late onstop must not fire the callback after unmount.
      cancelledRef.current = true;
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
      streamRef.current?.getTracks().forEach((t) => t.stop());
      ctxRef.current?.close().catch(() => {});
    };
  }, []);

  const noSound = state === "recording" && !heardVoice && elapsedMs >= NO_SOUND_HINT_MS;

  return { state, problem, elapsedMs, levels, heardVoice, noSound, start, pause, resume, finish, cancel };
}
