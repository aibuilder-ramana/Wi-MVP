"use client";
// Source of the profile: a public LinkedIn profile URL or a résumé (PDF /
// .docx) the backend turns into text. V2 (D42) first offers the three URLs
// guessed from the Google name and keeps "I don't have LinkedIn" one tap away.
import { useRouter } from "next/navigation";
import { useRef, useState, type ChangeEvent } from "react";
import {
  Button,
  Callout,
  IconTile,
  LinkField,
  Screen,
  ScreenHeader,
  ScreenTitle,
  SelectableCard,
  Spinner,
  UploadIcon,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { setLinkedin, uploadResume } from "@/lib/api/expert";
import { pathFor } from "@/lib/expert/routing";
import { setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { progressFor } from "@/lib/onboarding/steps";
import { linkedinProfileUrl, shortLinkedinUrl } from "@/lib/onboarding/linkedin";

export default function LinkedInOrResume() {
  const state = useStepGuard("linkedin");
  const progress = progressFor("linkedin", state.expert?.features);
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [url, setUrl] = useState(state.expert?.source?.linkedin_url ? shortLinkedinUrl(state.expert.source.linkedin_url) : "");
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [resumeMode, setResumeMode] = useState(false);
  // V2: tapping the card only picks the file; the button sends it.
  const [picked, setPicked] = useState<File | null>(null);

  if (state.status === "loading" || !state.expert) {
    return (
      <Screen header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  const expert = state.expert;
  const v2 = Boolean(expert.features?.onboarding_v2);
  const guesses = expert.linkedin_guesses ?? [];
  const source = expert.source;
  const validUrl = linkedinProfileUrl(url);
  const urlError = touched && url.trim() !== "" && !validUrl ? "Use your profile link: linkedin.com/in/your-name" : undefined;

  function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (v2) {
      setPicked(file);
      setError("");
      return;
    }
    void sendResume(file);
  }

  async function sendResume(file: File) {
    setBusy("resume");
    setError("");
    try {
      const updated = await uploadResume(file);
      setExpert(updated);
      router.replace(pathFor(updated));
    } catch (err) {
      setError(messageOf(err, v2));
    } finally {
      setBusy(null);
    }
  }

  async function saveUrl(target: string | null, pasted = false) {
    if (!target) return;
    setBusy(pasted ? "pasted" : target);
    setError("");
    try {
      const updated = await setLinkedin(target);
      setExpert(updated);
      router.replace(pathFor(updated));
    } catch (err) {
      setError(messageOf(err, v2));
    } finally {
      setBusy(null);
    }
  }

  const upload = (
    <>
      <input ref={inputRef} type="file" accept="application/pdf,.pdf,.docx" hidden onChange={onFile} />
      <button
        type="button"
        onClick={() => inputRef.current?.click()}
        disabled={busy !== null}
        className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border-dashed bg-surface-subtle px-4 py-7 text-center"
      >
        {busy === "resume" ? (
          <span className="flex items-center gap-2 text-ink" aria-live="polite">
            <Spinner size={18} className="text-brand-blue" />
            <span className="label">Reading your résumé…</span>
          </span>
        ) : picked ? (
          <>
            <UploadIcon size={26} className="text-brand-blue" />
            <span className="label break-all text-ink">{picked.name}</span>
            <span className="caption m-0 text-text-muted">Tap to choose a different file</span>
          </>
        ) : (
          <>
            <UploadIcon size={26} className="text-brand-blue" />
            <span className="label text-brand-blue">{source?.kind === "resume" ? "Upload a different résumé" : "Upload your résumé"}</span>
            <span className="caption m-0 text-text-muted">PDF or .docx, up to 5 MB</span>
          </>
        )}
      </button>
    </>
  );

  if (v2) {
    return (
      <Screen
        header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}
        footer={
          resumeMode ? (
            <>
              <Button disabled={!picked || busy !== null} busy={busy === "resume"} onClick={() => picked && void sendResume(picked)}>
                Continue with résumé
              </Button>
              <Button
                variant="link"
                disabled={busy !== null}
                onClick={() => {
                  setResumeMode(false);
                  setPicked(null);
                }}
              >
                Back to LinkedIn
              </Button>
            </>
          ) : (
            <>
              <Button
                disabled={!validUrl || busy !== null}
                busy={busy === "pasted"}
                onClick={() => void saveUrl(validUrl, true)}
              >
                Continue with LinkedIn
              </Button>
              <Button variant="link" disabled={busy !== null} onClick={() => setResumeMode(true)}>
                I don&apos;t have LinkedIn
              </Button>
            </>
          )
        }
      >
        <ScreenTitle
          title={resumeMode ? "Upload your résumé" : guesses.length > 0 ? "Is one of these your LinkedIn?" : "Your LinkedIn or résumé"}
          intro={
            resumeMode
              ? "Wi reads it to get to know your work. Nothing is posted."
              : guesses.length > 0
                ? "Tap the one that's yours. Wi reads it to get to know your work."
                : "Paste your LinkedIn profile, or upload your résumé."
          }
        />

        {source && (
          <SelectableCard
            state="connected"
            leading={
              <IconTile>
                <UploadIcon />
              </IconTile>
            }
            title={source.kind === "resume" ? source.file_name ?? "Résumé added" : "LinkedIn profile added"}
            detail={`${source.text_chars.toLocaleString()} characters read`}
          />
        )}

        {resumeMode ? (
          upload
        ) : (
          <>
            {guesses.map((guess) => (
              <SelectableCard
                key={guess}
                title={shortLinkedinUrl(guess)}
                detail={busy === guess ? "Reading your profile…" : undefined}
                state={busy === guess ? "selected" : "default"}
                onClick={() => busy === null && void saveUrl(guess)}
              />
            ))}
            <p className={guesses.length > 0 ? "caption m-0 text-center text-text-muted" : "hidden"}>or</p>
            <LinkField
              label="Or paste your LinkedIn URL"
              placeholder="linkedin.com/in/your-profile"
              value={url}
              onChange={setUrl}
              onBlur={() => setTouched(true)}
              valid={validUrl !== null}
              error={urlError}
            />
          </>
        )}

        {error && <Callout variant="consent">{error}</Callout>}
      </Screen>
    );
  }

  return (
    <Screen
      header={<ScreenHeader label="Join Wi as an expert" progress={progress} />}
      footer={
        <>
          <Button
            disabled={!validUrl || busy !== null}
            busy={busy === "pasted"}
            hint={url.trim() === "" ? "Upload your résumé or paste your LinkedIn profile" : undefined}
            onClick={() => void saveUrl(validUrl, true)}
          >
            Continue with LinkedIn
          </Button>
          {source && (
            <Button variant="link" onClick={() => router.replace(pathFor(expert))}>
              Keep what I already sent
            </Button>
          )}
        </>
      }
    >
      <ScreenTitle
        title="Your LinkedIn or résumé"
        intro="Wi reads it to get to know your work. Nothing is posted."
      />

      {source && (
        <SelectableCard
          state="connected"
          leading={
            <IconTile>
              <UploadIcon />
            </IconTile>
          }
          title={source.kind === "resume" ? source.file_name ?? "Résumé added" : "LinkedIn profile added"}
          detail={`${source.text_chars.toLocaleString()} characters read`}
        />
      )}

      {upload}

      <p className="caption m-0 text-center text-text-muted">or</p>

      <LinkField
        label="Your public LinkedIn URL"
        placeholder="linkedin.com/in/your-profile"
        value={url}
        onChange={setUrl}
        onBlur={() => setTouched(true)}
        valid={validUrl !== null}
        error={urlError}
      />

      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}

function messageOf(error: unknown, v2: boolean): string {
  if (error instanceof ApiError) {
    if (error.code === "linkedin_not_found") {
      return v2
        ? "We couldn't find that profile. Try another one."
        : "We couldn't read that profile. Check the link or upload your résumé.";
    }
    if (error.code === "no_text") {
      return "No readable text: a scanned PDF? Upload a PDF with text, or a .docx.";
    }
    if (error.status === 413) return "That file is too large (max 5 MB).";
    if (error.status === 415) return "That file type isn't supported. Use PDF or .docx.";
    return error.message;
  }
  return "We couldn't read that file. Try again.";
}
