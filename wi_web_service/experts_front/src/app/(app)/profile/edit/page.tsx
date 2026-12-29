"use client";
// Edit profile (owner, 2026-12-18): the same fields the sign-up's one search fills and the
// expert reviewed - headline, location, summary, experience, education, skills,
// certifications and links - plus their areas of expertise. Saving updates both the
// public profile (headline, about, city) and the About You details.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  AddField,
  Avatar,
  ChevronRightIcon,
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
import { generateExpertises, generateProfile, patchExpert, saveAboutDetails, setExpertiseStatus, uploadPhoto } from "@/lib/api/expert";
import { squareJpeg } from "@/components/public/PhotoEditButton";
import { formatDuration, formatMoney } from "@/lib/onboarding/pricing";
import type { ExpertiseOut, ExpertOut, LinkOut } from "@/lib/api/types";
import { setExpert, useExpert } from "@/lib/expert/store";

// Shared across StrictMode's double effect: one paid profile call.
let profileRequest: Promise<ExpertOut> | null = null;

// /profile/edit (owner, 2026-12-17: was /onboarding/profile): the expert edits their public profile.
// The one place to change anything on it (owner, 2026-12-29: no pencils on the
// Profile): photo, name, details, links, and the way to prices and hours.
export default function EditProfile() {
  const state = useExpert();
  const router = useRouter();
  const expert = state.expert;
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [headline, setHeadline] = useState("");
  const [about, setAbout] = useState("");
  const [city, setCity] = useState("");
  const [years, setYears] = useState("");
  const [experience, setExperience] = useState<string[]>([]);
  const [education, setEducation] = useState<string[]>([]);
  const [skills, setSkills] = useState<string[]>([]);
  const [certifications, setCertifications] = useState<string[]>([]);
  const [links, setLinks] = useState<LinkOut[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [expertisesError, setExpertisesError] = useState("");
  const triedExpertises = useRef(false);

  useEffect(() => {
    const profile = expert?.profile;
    if (!profile) return;
    const details = expert?.about_you?.details;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the server profile is the source of truth for the form initial values
    setFirstName(expert?.identity?.first_name ?? "");
    setLastName(expert?.identity?.last_name ?? "");
    setHeadline(details?.headline || profile.headline);
    setAbout(details?.summary || profile.about);
    setCity(details?.location || profile.city);
    setYears(profile.years_experience === null ? "" : String(profile.years_experience));
    setExperience(details?.experience ?? []);
    setEducation(details?.education ?? []);
    setSkills(details?.skills?.length ? details.skills : profile.expertise);
    setCertifications(details?.certifications ?? []);
    setLinks(expert?.onboarding?.links?.length ? expert.onboarding.links : details?.public_profiles ?? []);
  }, [expert?.profile, expert?.about_you?.details, expert?.onboarding?.links, expert?.identity]);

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

  const header = <ScreenHeader label="Edit profile" logo={false} onBack={() => router.push("/me")} backLabel="Back to Profile" />;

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
  // A name checked against an ID can't be changed here (the server refuses: name_locked).
  const nameLocked = expert.identity_check.status === "verified";
  const nameChanged = !nameLocked && (firstName.trim() !== (expert.identity?.first_name ?? "")
    || lastName.trim() !== (expert.identity?.last_name ?? ""));
  const formError =
    !nameLocked && (firstName.trim().length < 1 || firstName.trim().length > 60 || lastName.trim().length > 60)
      ? "Enter your first name (up to 60 characters)."
      : headline.trim().length < 2 || headline.trim().length > 80
      ? "The headline must be between 2 and 80 characters."
      : about.trim().length < 40 || about.trim().length > 2000
        ? "The about text must be between 40 and 2,000 characters."
        : city.trim().length < 1 || city.trim().length > 80
          ? "Enter your city."
          : age !== null && (!Number.isInteger(age) || age < 0 || age > 70)
            ? "Years of experience must be between 0 and 70."
            : "";

  async function saveAndContinue() {
    if (formError) {
      setError(formError);
      return;
    }
    setSaving(true);
    setError("");
    try {
      await patchExpert({
        ...(nameChanged ? { identity: { first_name: firstName.trim(), last_name: lastName.trim() || null } } : {}),
        profile: { headline: headline.trim(), about: about.trim(), city: city.trim(), years_experience: age },
      });
      setExpert(await saveAboutDetails({
        headline: headline.trim(), location: city.trim(), summary: about.trim(), experience, education,
        skills, certifications, public_profiles: links,
      }));
      router.push("/me");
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
        <>
          <Button disabled={saving || Boolean(formError)} busy={saving} onClick={() => void saveAndContinue()}>Save</Button>
          <Button variant="secondary" onClick={() => router.push("/me")}>Cancel</Button>
        </>
      }
    >
      <ScreenTitle title="Edit profile" intro="What people see on your Wi page. Keep it accurate - you can change it any time." />
      <Section title="Photo and name">
        <PhotoField name={`${firstName} ${lastName}`.trim()} src={expert.identity?.avatar_url ?? undefined} />
        <div className="grid gap-3.5 sm:grid-cols-2">
          <TextField label="First name" value={firstName} maxLength={60} disabled={nameLocked}
                     onChange={(e) => setFirstName(e.target.value)} />
          <TextField label="Last name" value={lastName} maxLength={60} disabled={nameLocked} helper="Optional"
                     onChange={(e) => setLastName(e.target.value)} />
        </div>
        {nameLocked && <p className="caption m-0 text-text-muted">Your name was checked against your ID, so it can&rsquo;t be changed here.</p>}
      </Section>
      <Section title="Overview">
        <TextField label="Headline" value={headline} maxLength={80} helper="Your role and where, e.g. Paediatrician · Manipal Hospital"
                   onChange={(e) => setHeadline(e.target.value)} />
        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-[minmax(0,1fr)_180px]">
          <TextField label="Location" value={city} maxLength={80} onChange={(e) => setCity(e.target.value)} />
          <TextField label="Years of experience" inputMode="numeric" value={years} helper="Optional"
                     onChange={(e) => setYears(e.target.value.replace(/\D/g, "").slice(0, 2))} />
        </div>
        <TextArea label="Summary" rows={6} value={about} onChange={(e) => setAbout(e.target.value)} />
      </Section>
      <ListSection title="Experience" items={experience} onChange={setExperience} placeholder="Role, Organisation (years)" />
      <ListSection title="Education" items={education} onChange={setEducation} placeholder="Degree, Institution (year)" />
      <TagSection title="Skills" tags={skills} onChange={setSkills} addLabel="Add skill" />
      <ListSection title="Certifications" items={certifications} onChange={setCertifications} placeholder="Licence or certificate, issuer" />
      <LinksSection links={links} onChange={setLinks} />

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

      <Section title="Prices and hours">
        <MoreRow href="/prices" label="Prices and call lengths"
                 value={expert.offerings.length
                   ? [...expert.offerings].sort((a, b) => a.duration_minutes - b.duration_minutes)
                       .map((o) => `${formatDuration(o.duration_minutes)} · ${formatMoney(o.price_minor / 100, o.currency)}`).join(", ")
                   : "Not set yet"} />
        <MoreRow href="/calendar/availability" label="Your hours" value="When people can book you" />
      </Section>

      {(error || formError) && <Callout variant="consent">{error || formError}</Callout>}
    </Screen>
  );
}

/** The photo: picked, cropped square in the browser, uploaded at once (no Save needed). */
function PhotoField({ name, src }: { name: string; src?: string }) {
  const input = useRef<HTMLInputElement>(null);
  const [shown, setShown] = useState(src);
  const [state, setState] = useState<"idle" | "busy" | "failed">("idle");
  async function picked(file: File | undefined) {
    if (!file) return;
    setState("busy");
    try {
      const image = await squareJpeg(file);
      setExpert(await uploadPhoto(image));
      setShown(URL.createObjectURL(image));
      setState("idle");
    } catch {
      setState("failed");
    }
  }
  return (
    <div className="flex items-center gap-4">
      <Avatar name={name || "Wi user"} src={shown} size="lg" />
      <div className="flex flex-col gap-1">
        <Button variant="secondary" busy={state === "busy"} onClick={() => input.current?.click()}>
          {shown ? "Change photo" : "Add photo"}
        </Button>
        {state === "failed" && <span role="alert" className="caption text-danger-text">Couldn’t upload. Try a JPEG or PNG.</span>}
      </div>
      <input ref={input} type="file" accept="image/jpeg,image/png,image/webp" hidden
             onChange={(e) => { void picked(e.target.files?.[0]); e.target.value = ""; }} />
    </div>
  );
}

/** A setting kept on its own page (prices, hours): what it is now, and the way there. */
function MoreRow({ href, label, value }: { href: string; label: string; value: string }) {
  return (
    <Link href={href} className="-mx-2 flex items-center justify-between gap-3 rounded-lg px-2 py-2.5 text-ink no-underline hover:bg-surface-subtle hover:text-ink">
      <span className="flex min-w-0 flex-col">
        <span className="text-[15px] font-medium">{label}</span>
        <span className="truncate text-[13px] text-text-secondary">{value}</span>
      </span>
      <ChevronRightIcon size={18} className="shrink-0 text-text-muted" />
    </Link>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3.5 rounded-2xl border border-border-subtle bg-surface-card p-4 sm:p-5">
      <h2 className="m-0 text-[13px] font-semibold uppercase tracking-[0.04em] text-text-muted">{title}</h2>
      {children}
    </section>
  );
}

/** Lines the expert can remove or add to (experience, education, certifications). */
function ListSection({ title, items, onChange, placeholder }: {
  title: string; items: string[]; onChange: (items: string[]) => void; placeholder: string;
}) {
  const [adding, setAdding] = useState(false);
  return (
    <Section title={title}>
      {items.length > 0 ? (
        <ul className="m-0 flex list-none flex-col p-0">
          {items.map((item, i) => (
            <li key={`${item}-${i}`} className="flex items-center gap-3 border-b border-border-subtle py-2.5 last:border-0">
              <span className="flex-1 text-[14.5px] text-ink">{item}</span>
              <TextAction onClick={() => onChange(items.filter((_, j) => j !== i))}>Remove</TextAction>
            </li>
          ))}
        </ul>
      ) : !adding && <p className="caption m-0 text-text-muted">Nothing yet.</p>}
      {adding ? (
        <AddField placeholder={placeholder} autoFocus onCancel={() => setAdding(false)}
                  onAdd={(value) => { onChange([...items, value]); return true; }} />
      ) : (
        <TextAction iconAfter onClick={() => setAdding(true)}>Add</TextAction>
      )}
    </Section>
  );
}

/** The links on the public page: their sites, LinkedIn and what the search found. */
function LinksSection({ links, onChange }: { links: LinkOut[]; onChange: (links: LinkOut[]) => void }) {
  const [adding, setAdding] = useState(false);
  function add(value: string) {
    const url = /^https?:\/\//i.test(value) ? value : `https://${value}`;
    try {
      const host = new URL(url).hostname.replace(/^www\./, "");
      if (!host.includes(".") || links.some((l) => l.url === url)) return false;
      onChange([...links, { url, label: host.includes("linkedin.com") ? "LinkedIn" : host, title: "" }]);
      return true;
    } catch {
      return false;
    }
  }
  return (
    <Section title="Links">
      {links.length > 0 ? (
        <ul className="m-0 flex list-none flex-col p-0">
          {links.map((link) => (
            <li key={link.url} className="flex items-center gap-3 border-b border-border-subtle py-2.5 last:border-0">
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="text-[14.5px] font-medium text-ink">{link.label}</span>
                <a href={link.url} target="_blank" rel="noreferrer" className="caption truncate text-text-secondary no-underline hover:text-ink">
                  {link.url.replace(/^https?:\/\/(www\.)?/, "")}
                </a>
              </span>
              <TextAction onClick={() => onChange(links.filter((x) => x.url !== link.url))}>Remove</TextAction>
            </li>
          ))}
        </ul>
      ) : !adding && <p className="caption m-0 text-text-muted">No links yet.</p>}
      {adding ? (
        <AddField placeholder="yourwebsite.com" autoFocus onCancel={() => setAdding(false)} onAdd={add} />
      ) : (
        <TextAction iconAfter onClick={() => setAdding(true)}>Add a link</TextAction>
      )}
    </Section>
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
    <div className="flex flex-col gap-3 rounded-2xl border border-border-subtle bg-surface-card p-4 sm:p-5">
      <div className="flex items-center justify-between gap-3">
        <h2 className="m-0 text-[13px] font-semibold uppercase tracking-[0.04em] text-text-muted">{title}</h2>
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
      <h2 className="h3 m-0 text-ink">Your areas of expertise</h2>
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
