"use client";
// The AI drafts the profile from the source and the answer; the expert fixes
// it and confirms their expertises. Both are server state: every write
// returns the full ExpertOut.
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  AddField,
  Badge,
  Button,
  Callout,
  Screen,
  ScreenHeader,
  ScreenTitle,
  Spinner,
  TextAction,
  TextArea,
  TextField,
  ValueChip,
} from "@/components/ui";
import { ApiError } from "@/lib/api/client";
import { generateExpertises, generateProfile, patchExpert, setExpertiseStatus } from "@/lib/api/expert";
import type { ExpertiseOut, ExpertOut } from "@/lib/api/types";
import { pathFor } from "@/lib/expert/routing";
import { setExpert } from "@/lib/expert/store";
import { useStepGuard } from "@/lib/expert/use-guard";
import { progressFor } from "@/lib/onboarding/steps";

// Shared across StrictMode's double effect: one paid profile call.
let profileRequest: Promise<ExpertOut> | null = null;

export default function Profile() {
  const state = useStepGuard("profile");
  const progress = progressFor("profile", state.expert?.features);
  const router = useRouter();
  const expert = state.expert;
  const [headline, setHeadline] = useState("");
  const [about, setAbout] = useState("");
  const [city, setCity] = useState("");
  const [years, setYears] = useState("");
  const [expertise, setExpertise] = useState<string[]>([]);
  const [extras, setExtras] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [expertisesError, setExpertisesError] = useState("");
  const triedExpertises = useRef(false);

  useEffect(() => {
    const profile = expert?.profile;
    if (!profile) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the server profile is the source of truth for the form initial values
    setHeadline(profile.headline);
    setAbout(profile.about);
    setCity(profile.city);
    setYears(profile.years_experience === null ? "" : String(profile.years_experience));
    setExpertise(profile.expertise);
    setExtras(profile.extras);
  }, [expert?.profile]);

  useEffect(() => {
    if (!expert || expert.profile || profileRequest) return;
    const request = generateProfile();
    profileRequest = request;
    request
      .then((updated) => {
        profileRequest = null;
        setExpert(updated);
      })
      .catch((err: unknown) => {
        profileRequest = null;
        setError(messageOf(err));
      });
  }, [expert]);

  useEffect(() => {
    if (!expert?.profile || expert.expertises.length > 0 || triedExpertises.current) return;
    triedExpertises.current = true;
    generateExpertises()
      .then(setExpert)
      .catch((err: unknown) => setExpertisesError(messageOf(err)));
  }, [expert?.profile, expert?.expertises.length]);

  // Opened again after sign-up (the dashboard's "Edit profile"): an app page, not a sign-up step.
  const editing = Boolean(expert && expert.lifecycle !== "onboarding");
  const header = editing
    ? <ScreenHeader label="Edit profile" logo={false} onBack={() => router.push("/me")} backLabel="Back to Profile" />
    : <ScreenHeader label="Join Wi as an expert" progress={progress} />;

  if (state.status === "loading" || !expert) {
    return (
      <Screen header={header}>
        <div className="flex flex-1 items-center justify-center">
          <Spinner size={24} className="text-brand-blue" />
        </div>
      </Screen>
    );
  }

  if (!expert.profile) {
    return (
      <Screen header={header}>
        <div className="flex flex-1 flex-col items-center justify-center gap-4">
          {error ? (
            <>
              <Callout variant="consent">{error}</Callout>
              <Button onClick={() => window.location.reload()}>Try again</Button>
            </>
          ) : (
            <>
              <Spinner size={24} className="text-brand-blue" />
              <p className="body m-0 text-text-secondary">Putting your profile together…</p>
            </>
          )}
        </div>
      </Screen>
    );
  }

  const age = years === "" ? null : Number(years);
  const formError =
    headline.trim().length < 2 || headline.trim().length > 80
      ? "The headline must be between 2 and 80 characters."
      : about.trim().length < 40 || about.trim().length > 2000
        ? "The about text must be between 40 and 2,000 characters."
        : city.trim().length < 1 || city.trim().length > 80
          ? "Enter your city."
          : age !== null && (!Number.isInteger(age) || age < 0 || age > 70)
            ? "Years of experience must be between 0 and 70."
            : expertise.length < 1 || expertise.length > 10
              ? "Add between 1 and 10 expertise tags."
              : extras.length > 8
                ? "Add at most 8 extras."
                : "";

  async function saveAndContinue() {
    if (formError) {
      setError(formError);
      return;
    }
    setSaving(true);
    setError("");
    try {
      const updated = await patchExpert({
        profile: {
          headline: headline.trim(),
          about: about.trim(),
          city: city.trim(),
          years_experience: age,
          expertise,
          extras,
        },
      });
      setExpert(updated);
      router.replace(pathFor(updated));
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Screen
      header={header}
      footer={
        <Button disabled={saving || Boolean(formError)} busy={saving} hint={formError || undefined} onClick={() => void saveAndContinue()}>
          {editing ? "Save" : "Looks good"}
        </Button>
      }
    >
      <ScreenTitle title="Here's your Wi profile" intro="Fix anything that's off." />
      <div className="flex flex-col gap-3.5">
        <TextField label="Headline" value={headline} maxLength={80} onChange={(e) => setHeadline(e.target.value)} />
        <TextArea label="About" rows={6} value={about} onChange={(e) => setAbout(e.target.value)} />
        <TextField label="City" value={city} maxLength={80} onChange={(e) => setCity(e.target.value)} />
        <TextField
          label="Years of experience"
          inputMode="numeric"
          value={years}
          onChange={(e) => setYears(e.target.value.replace(/\D/g, "").slice(0, 2))}
          helper="Optional"
        />
        <TagSection title="Expertise" tags={expertise} onChange={setExpertise} addLabel="Add expertise" />
        <TagSection title="More" tags={extras} onChange={setExtras} addLabel="Add" addPlaceholder="Add a topic/interest" />
      </div>

      <Expertises
        expert={expert}
        error={expertisesError}
        onRetry={() => {
          triedExpertises.current = false;
          setExpertisesError("");
          generateExpertises()
            .then(setExpert)
            .catch((err: unknown) => setExpertisesError(messageOf(err)));
        }}
      />

      {error && <Callout variant="consent">{error}</Callout>}
    </Screen>
  );
}

function TagSection({
  title,
  tags,
  onChange,
  addLabel,
  addPlaceholder,
}: {
  title: string;
  tags: string[];
  onChange: (tags: string[]) => void;
  addLabel: string;
  addPlaceholder?: string;
}) {
  const [adding, setAdding] = useState(false);

  function add(value: string) {
    if (tags.some((tag) => tag.toLowerCase() === value.toLowerCase())) return false;
    onChange([...tags, value]);
    return true;
  }

  return (
    <div className="flex flex-col gap-2 border-t border-border-subtle pt-3.5">
      <div className="flex items-center justify-between gap-3 pb-0.75">
        <p className="type-overline m-0 uppercase text-text-muted">{title}</p>
        {!adding && (
          <TextAction iconAfter onClick={() => setAdding(true)}>
            {addLabel}
          </TextAction>
        )}
      </div>
      {tags.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {tags.map((tag) => (
            <ValueChip key={tag} label={tag} onRemove={() => onChange(tags.filter((t) => t !== tag))} />
          ))}
        </div>
      )}
      {adding && (
        <AddField
          placeholder={addPlaceholder ?? addLabel}
          autoFocus
          onAdd={add}
          onCancel={() => setAdding(false)}
        />
      )}
    </div>
  );
}

function Expertises({ expert, error, onRetry }: { expert: ExpertOut; error: string; onRetry: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);

  async function setStatus(item: ExpertiseOut, status: "confirmed" | "not_me") {
    setBusy(item.expertise);
    try {
      const updated = await setExpertiseStatus(item.expertise, status);
      setExpert(updated);
    } finally {
      setBusy(null);
    }
  }

  if (error) {
    return (
      <Callout variant="consent">
        {error}{" "}
        <TextAction onClick={onRetry}>Try again</TextAction>
      </Callout>
    );
  }

  if (expert.expertises.length === 0) {
    return (
      <p className="caption m-0 flex items-center gap-2 text-text-secondary" aria-live="polite">
        <Spinner size={14} className="text-brand-blue" /> Naming your expertises…
      </p>
    );
  }

  const v2 = Boolean(expert.features?.onboarding_v2);

  return (
    <section className="flex flex-col gap-3">
      <h2 className="h3 m-0 text-ink">Your work</h2>
      <p className="caption m-0 text-text-secondary">
        {v2 ? "How Wi describes what you do." : "How Wi describes what you do. Some kinds of work need a registration Wi checks later."}
      </p>
      {expert.expertises.map((item) => (
        <div key={item.expertise} className="flex flex-col gap-2 rounded-xl border border-border-subtle bg-surface-card p-3.5">
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="label text-ink">{item.title}</span>
              {item.covers.length > 0 && <span className="caption text-text-secondary">{item.covers.join(" · ")}</span>}
              {item.credential_rule && !v2 && (
                <span className="caption text-text-muted">
                  Verification will ask for your {item.credential_rule.number_label.toLowerCase()}.
                </span>
              )}
            </div>
            {item.status === "confirmed" ? (
              <Badge variant="verified">Yours</Badge>
            ) : item.status === "not_me" ? (
              <Badge variant="optional">Not you</Badge>
            ) : (
              <Badge variant="ai">Suggested</Badge>
            )}
          </div>
          {item.status !== "not_me" && (
            <div className="flex flex-wrap gap-x-4 gap-y-2">
              {item.status !== "confirmed" && (
                <TextAction disabled={busy === item.expertise} onClick={() => void setStatus(item, "confirmed")}>
                  This is me
                </TextAction>
              )}
              <TextAction disabled={busy === item.expertise} onClick={() => void setStatus(item, "not_me")}>
                Not me
              </TextAction>
            </div>
          )}
        </div>
      ))}
    </section>
  );
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "ai_budget") return "You've reached today's AI limit.";
    if (error.code === "ai_failed") return "The AI step failed. Please try again.";
    if (error.code === "wrong_lifecycle") return "Add a source and an answer first.";
    return error.message;
  }
  return "We couldn't update your profile. Try again.";
}
