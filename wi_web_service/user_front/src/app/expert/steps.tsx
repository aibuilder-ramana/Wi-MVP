"use client";
// Expert sign-up after the number is verified (onboarding v3, the "Wi Expert
// Onboarding" canvas; owner 2026-12-16), in this app's look. The server says
// which step is next (wi_expert expert_onboarding/state.py _next_action_v3):
// Google -> LinkedIn -> CV -> enriched About You -> name/city -> links -> expertise -> terms -> done.
// Every step sits in one frame (StepFrame): a named step tracker, an icon with
// the heading, the content, and the main button - pinned to the bottom on a phone.
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import {
  CalendarIcon, CheckIcon, ChevronLeftIcon, ChevronRightIcon, CloseIcon, ExternalLinkIcon, FileTextIcon, GlobeIcon, GoogleMark,
  LinkIcon, LockIcon, MailIcon, MapPinIcon, MessageCircleIcon, PlusIcon, ShieldCheckIcon, SparkleIcon, Spinner, UploadIcon,
  UserIcon, cn,
} from "@/components/ui";
import { primary } from "@/components/wi/PhoneField";

const DASHBOARD = "/experts/me";
const TERMS_VERSION = "2026-12-01";      // wi_expert expert_onboarding/rules.py CURRENT_CONSENTS
const TERMS_URL = "https://getwi.app/terms.html";
const PRIVACY_URL = "https://getwi.app/privacy-policy.html";

type Link = { url: string; label: string; title: string };
type LinkedInCandidate = { url: string; name: string; headline: string; source: "cv" | "search"; match: "strong" | "possible" };
type Expertise = { expertise: string; title: string; status: "proposed" | "confirmed" | "not_me" };
type AboutDetails = { summary: string; headline: string; location: string; experience: string[]; education: string[];
                      skills: string[]; certifications: string[]; public_profiles: Link[] };
export type Expert = {
  next_action: string;
  identity: { first_name: string; last_name: string | null; avatar_url: string | null } | null;
  source: { kind: string; file_name: string | null } | null;
  onboarding: { city: string; identity_confirmed: boolean; linkedin_answered: boolean; has_linkedin: boolean;
                linkedin_url: string; cv_skipped: boolean; enrichment_attempted: boolean; about_you_reviewed: boolean;
                links_found: Link[]; links: Link[]; links_reviewed: boolean;
                linkedin_guessed: boolean; linkedin_candidates: LinkedInCandidate[]; linkedin_source: string;
                websites: Link[]; websites_answered: boolean } | null;
  about_you: { answer: string; details: AboutDetails | null; reviewed: boolean } | null;
  expertises: Expertise[];
  lifecycle: string;
};

type Result<T> = { ok: true; data: T } | { ok: false; status: number; message: string };

async function call<T>(path: string, init?: RequestInit): Promise<Result<T>> {
  try {
    const response = await fetch(path, { credentials: "same-origin", ...init });
    const data = (await response.json().catch(() => null)) as (T & { detail?: unknown }) | null;
    if (response.ok && data) return { ok: true, data };
    const detail = data?.detail;
    const message = typeof detail === "string" ? detail : "Something went wrong. Please try again.";
    return { ok: false, status: response.status, message };
  } catch {
    return { ok: false, status: 0, message: "No connection. Please try again." };
  }
}

const json = (method: string, body?: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body),
});

const go = (path: string) => {
  window.location.assign(path);
};

/** Google first (it makes the expert), then whatever the server says is next. */
export function ExpertSteps({ google }: { google: string | null }) {
  const [expert, setExpert] = useState<Expert | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    const r = await call<Expert>("/api/me/expert");
    setLoading(false);
    if (r.ok) setExpert(r.data);
    else if (r.status !== 404) setError(r.message);       // 404: no expert yet - Google comes first
  }, []);
  useEffect(() => {
    const first = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(first);
  }, [load]);

  // Back (owner, 2026-12-18): any step after Google can be opened again with what they gave;
  // Continue saves it and the server says where they carry on (a changed answer that fed the
  // one search makes the search run again).
  const [view, setView] = useState<string | null>(null);
  const update = (next: Expert) => { setExpert(next); setView(null); window.scrollTo(0, 0); };
  const done = !!expert && (expert.next_action === "none" || expert.lifecycle !== "onboarding");
  useEffect(() => {
    if (done) go(DASHBOARD);           // signed up: the expert dashboard
  }, [done]);

  if (loading || done) return <Centre><Spinner size={22} className="text-text-muted" /></Centre>;
  if (error) return <Notice tone="error">{error}</Notice>;
  if (!expert) return <GoogleStep result={google} onDone={() => { setLoading(true); void load(); }} />;
  const step = view ?? expert.next_action;
  const previous = BACK[step];
  const back = previous ? () => { setView(previous); window.scrollTo(0, 0); } : undefined;
  return (
    <BackContext.Provider value={back}>
      <div key={step}>{stepFor(step, expert, update)}</div>
    </BackContext.Provider>
  );
}

const BACK: Record<string, string> = {
  add_cv: "confirm_identity", linkedin: "add_cv", add_websites: "linkedin", review_about_you: "add_websites",
  review_links: "add_websites", choose_expertise: "review_about_you", accept_terms: "choose_expertise",
};
const BackContext = createContext<(() => void) | undefined>(undefined);

function stepFor(step: string, expert: Expert, update: (e: Expert) => void) {
  switch (step) {
    case "confirm_identity": return <IdentityStep expert={expert} onDone={update} />;
    case "add_cv": return <CvStep expert={expert} onDone={update} />;
    case "linkedin": return <LinkedInStep expert={expert} onDone={update} />;
    case "add_websites": return <WebsitesStep expert={expert} onDone={update} />;
    case "enrich_about_you": return <EnrichStep onDone={update} />;
    // The links are part of the About You review (owner, 2026-12-18): one page, not two.
    case "review_about_you":
    case "review_links": return <AboutYouStep expert={expert} onDone={update} />;
    case "choose_expertise": return <ExpertiseStep expert={expert} onDone={update} />;
    case "accept_terms": return <TermsStep onDone={update} />;
    case "complete": return <FinishStep onDone={update} />;
    default: return <Notice tone="error">This step isn&apos;t ready yet. Please try again later.</Notice>;
  }
}

// --- The frame every step sits in ---------------------------------------------------

const STEPS = ["Verify", "Google", "Profile", "Expertise"] as const;
type StepName = (typeof STEPS)[number];

export function StepFrame({ step, icon, title, lead, children, footer }: {
  step: StepName | null; icon?: ReactNode; title: ReactNode; lead?: ReactNode; children?: ReactNode; footer?: ReactNode;
}) {
  const at = step ? STEPS.indexOf(step) : -1;
  const back = useContext(BackContext);
  // A wide screen (owner, 2026-12-17: "never a phone view on desktop"): two columns -
  // where you are in the sign-up on the left, the step on the right. A phone: the
  // tracker on top and the main button pinned to the bottom, as in the canvas.
  return (
    <div className="flex flex-col gap-7 lg:grid lg:grid-cols-[260px_minmax(0,1fr)] lg:items-start lg:gap-16">
      <StepRail at={at} />
      <div className="flex flex-col gap-7">
        {step && <nav aria-label={`Step ${at + 1} of ${STEPS.length}: ${step}`} className="flex flex-col gap-2.5 lg:hidden">
          <div className="flex gap-1.5">
            {STEPS.map((name, i) => (
              <span key={name} className={cn("h-1 flex-1 rounded-pill transition-colors", i <= at ? "bg-brand-blue" : "bg-surface-sunk")} />
            ))}
          </div>
          <div className="flex justify-between text-[12px] font-medium">
            {STEPS.map((name, i) => (
              <span key={name} className={i === at ? "text-ink" : i < at ? "text-text-secondary" : "text-text-muted"}>
                {i < at ? "✓ " : ""}{name}
              </span>
            ))}
          </div>
        </nav>}
        <div className="flex flex-col gap-3">
          {back && (
            <button type="button" onClick={back}
                    className="-ml-1 inline-flex w-fit items-center gap-0.5 rounded-md py-1 pr-2 text-[14px] font-medium text-text-secondary hover:text-ink">
              <ChevronLeftIcon size={18} />Back
            </button>
          )}
          {icon && (
            <span className="flex size-11 items-center justify-center rounded-xl border border-border-subtle bg-surface-card text-ink shadow-card">
              {icon}
            </span>
          )}
          <h1 className="m-0 text-[26px] font-semibold leading-8 tracking-[-0.02em] text-ink lg:text-[30px] lg:leading-9">{title}</h1>
          {lead && <p className="m-0 text-[15px] leading-6 text-text-secondary">{lead}</p>}
        </div>
        {children && <div className="flex flex-col gap-4">{children}</div>}
        {footer && (
          // A phone: the main button stays at the bottom of the screen. A wide screen: in a row on the right.
          <div className="sticky bottom-0 -mx-4 mt-auto flex flex-col gap-2.5 border-t border-border-subtle bg-surface-card/95 px-4 pb-4 pt-3 backdrop-blur sm:static sm:mx-0 sm:border-0 sm:bg-transparent sm:p-0 sm:backdrop-blur-none lg:mt-2 lg:flex-row-reverse lg:items-center lg:justify-start lg:gap-4 lg:border-t lg:pt-6 lg:[&>*]:w-auto lg:[&>*]:min-w-[180px]">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

const STEP_DETAIL: Record<StepName, string> = {
  Verify: "Your mobile number, on WhatsApp",
  Google: "Your email and calendar",
  Profile: "Who you are and where to find you",
  Expertise: "What you help people with",
};

/** The left column on a wide screen: the four steps, or (before they start) what an expert gets. */
function StepRail({ at }: { at: number }) {
  // The first screen a newcomer sees (the number step; /expert has no welcome screen) shows
  // why experts join (#410's copy); from step 2 on, where you are in the sign-up.
  if (at <= 0) {
    return (
      <aside className="hidden lg:sticky lg:top-10 lg:flex lg:flex-col lg:gap-6">
        <p className="m-0 text-[13px] font-medium text-text-muted">Turn your expertise into opportunity</p>
        <ul className="m-0 flex list-none flex-col gap-5 p-0">
          {[
            { icon: <MessageCircleIcon size={17} />, title: "Grow your client base", detail: "Connect with people who need your expertise." },
            { icon: <CalendarIcon size={17} />, title: "Earn on your terms", detail: "Set your own rates. Choose your own hours." },
            { icon: <ShieldCheckIcon size={17} />, title: "Stand out as a trusted expert", detail: "Build credibility with your Wi-verified profile." },
          ].map((p) => (
            <li key={p.title} className="flex gap-3.5">
              <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-card text-ink ring-1 ring-border-subtle">{p.icon}</span>
              <span className="flex flex-col gap-0.5">
                <span className="text-[14.5px] font-medium text-ink">{p.title}</span>
                <span className="text-[13px] leading-5 text-text-secondary">{p.detail}</span>
              </span>
            </li>
          ))}
        </ul>
      </aside>
    );
  }
  return (
    <aside className="hidden lg:sticky lg:top-10 lg:flex lg:flex-col lg:gap-6">
      <div className="flex flex-col gap-1">
        <p className="m-0 text-[13px] font-medium text-text-muted">Become an expert</p>
        <p className="m-0 text-[20px] font-semibold tracking-[-0.015em] text-ink">
          Step {at + 1} of {STEPS.length}
        </p>
      </div>
      <ol className="m-0 flex list-none flex-col p-0">
        {STEPS.map((name, i) => {
          const done = i < at;
          const now = i === at;
          return (
            <li key={name} className="relative flex gap-3.5 pb-6 last:pb-0">
              {i < STEPS.length - 1 && (
                <span aria-hidden className={cn("absolute left-[13px] top-8 h-[calc(100%-28px)] w-px", done ? "bg-brand-blue" : "bg-border-subtle")} />
              )}
              <span className={cn("relative flex size-7 shrink-0 items-center justify-center rounded-full text-[12.5px] font-semibold",
                                  done ? "bg-brand-blue text-white"
                                    : now ? "bg-surface-card text-brand-blue ring-2 ring-brand-blue"
                                      : "bg-surface-card text-text-muted ring-1 ring-border-subtle")}>
                {done ? <CheckIcon size={14} /> : i + 1}
              </span>
              <span aria-current={now ? "step" : undefined} className="flex flex-col gap-0.5 pt-0.5">
                <span className={cn("text-[14.5px]", now ? "font-semibold text-ink" : done ? "text-text-secondary" : "text-text-muted")}>{name}</span>
                <span className="text-[12.5px] text-text-muted">{STEP_DETAIL[name]}</span>
              </span>
            </li>
          );
        })}
      </ol>
      <p className="m-0 flex items-start gap-2 border-t border-border-subtle pt-5 text-[12.5px] leading-5 text-text-muted">
        <LockIcon size={14} className="mt-0.5 shrink-0" />Your number stays private and is never shown on your profile.
      </p>
    </aside>
  );
}

// Google's sign-in button style (white, a thin border, the colour "G"; Google's branding guidelines),
// padded so it never touches its edges when it shrinks to fit on a wide screen.
const googleButton = "inline-flex h-12 w-full items-center justify-center gap-3 rounded-xl border border-border-control bg-surface-card px-6 "
  + "text-[15px] font-medium text-ink no-underline transition-colors hover:bg-surface-subtle hover:text-ink";

export const textButton = "self-center text-sm font-medium text-text-secondary underline-offset-4 hover:text-ink hover:underline";

// --- Google -----------------------------------------------------------------------

type Connected = { connected: boolean; email?: string; ready?: boolean };

function GoogleStep({ result, onDone }: { result: string | null; onDone: () => void }) {
  const tz = typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : "";
  const href = `/auth/expert-google?${new URLSearchParams({ tz: tz || "" }).toString()}`;
  // One Google account serves both sides (owner, 2026-12-17): already connected as a user? Use it.
  const [connected, setConnected] = useState<Connected | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // The parent passes a new onDone each render: keep the latest without re-running effects.
  const done = useRef(onDone);
  useEffect(() => { done.current = onDone; }, [onDone]);
  const takeConnected = useCallback(async () => {
    setBusy(true);
    const r = await call<{ status: string }>("/auth/expert-google/use-connected", json("POST", { tz }));
    setBusy(false);
    if (r.ok) done.current();
    else setError(r.message);
  }, [tz]);
  // A Wi user whose Gmail and Calendar are already connected (owner, 2026-12-17: "mobile number
  // and Gmail are not required again"): the step uses that account by itself and moves on.
  const auto = useRef(false);
  useEffect(() => {
    void call<Connected>("/auth/expert-google/connected").then((r) => {
      const found = r.ok ? r.data : { connected: false };
      setConnected(found);
      if (found.connected && found.ready && !auto.current) {
        auto.current = true;
        void takeConnected();
      }
    });
  }, [takeConnected]);
  if (!connected || (connected.ready && busy)) {
    return <Centre><Spinner size={22} className="text-text-muted" /></Centre>;
  }

  if (connected.connected && connected.ready) {
    return (
      <StepFrame step="Google" icon={<GoogleMark size={20} />} title="Use your Google account"
                 lead="It's already connected to Wi, so you don't need to connect it again."
                 footer={<button type="button" disabled={busy} onClick={() => void takeConnected()} className={primary}>
                   {busy ? <Spinner size={16} /> : "Continue"}
                 </button>}>
        <Card>
          <Row icon={<GoogleMark size={18} />} title={connected.email ?? "Google"} detail="Google Calendar connected" end={<Check />} />
        </Card>
        {error && <Notice tone="error">{error}</Notice>}
      </StepFrame>
    );
  }
  return (
    <StepFrame step="Google" icon={<GoogleMark size={20} />} title="Connect your Google account"
               lead={connected.connected ? `We'll add Calendar to ${connected.email}, for your consultations.`
                 : "Wi uses it to run your consultations. You'll choose the account on Google's screen."}
               footer={<a href={href} className={googleButton}>
                 <GoogleMark size={18} />
                 Connect Google
               </a>}>
      {result && result !== "ok" && (
        <Notice tone="error">
          <strong className="font-semibold">Google isn&apos;t connected yet.</strong>{" "}
          {result === "account" ? "Choose your connected Google account or disconnect it in Wi Connectors first."
            : result === "permission" || result === "denied" ? "Allow Calendar access so Wi can manage bookings. Gmail is optional."
            : "That didn't work. Please try again."}
        </Notice>
      )}
      <Card title="What we'll ask for, and why">
        <Row icon={<MailIcon size={18} />} title="Gmail (optional)" detail="To find emails and send replies you approve" />
        <Divider />
        <Row icon={<CalendarIcon size={18} />} title="Calendar" detail="To know when you're free and add bookings" />
      </Card>
      <Hint icon={<LockIcon size={15} />}>You’ll review permissions before connecting.</Hint>
    </StepFrame>
  );
}

// --- LinkedIn -----------------------------------------------------------------------

function LinkedInStep({ expert, onDone }: { expert: Expert; onDone: (e: Expert) => void }) {
  // Owner, 2026-12-18: we find their LinkedIn - a link in the CV, else one LinkedIn-only search
  // (ranked against the CV when there is one). Every match and the paste box are on one
  // screen: pick one, or paste your own. Never an invented address.
  const asked = useRef(false);
  const ob = expert.onboarding;
  const [guessing, setGuessing] = useState(!ob?.linkedin_guessed);
  const [candidates, setCandidates] = useState<LinkedInCandidate[]>(ob?.linkedin_candidates ?? []);
  const known = ob?.linkedin_url ?? "";
  const [picked, setPicked] = useState(candidates.some((c) => c.url === known) ? known : candidates.length === 1 ? candidates[0].url : "");
  const [url, setUrl] = useState(known && !candidates.some((c) => c.url === known) ? known : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const hasCv = expert.source?.kind === "resume";

  useEffect(() => {
    if (!guessing || asked.current) return;
    asked.current = true;
    void call<Expert>("/api/me/expert/linkedin/guess", json("POST")).then((r) => {
      if (r.ok) {
        const found = r.data.onboarding?.linkedin_candidates ?? [];
        setCandidates(found);
        if (found.length === 1) setPicked(found[0].url);
      }
      setGuessing(false);
    });
  }, [guessing]);

  const save = async (hasLinkedIn: boolean, linkedinUrl: string, source: "cv" | "picked" | "pasted") => {
    setBusy(true);
    setError("");
    const r = await call<Expert>("/api/me/expert/linkedin", json("PUT", {
      has_linkedin: hasLinkedIn, linkedin_url: hasLinkedIn ? linkedinUrl.trim() : "", source,
    }));
    setBusy(false);
    if (r.ok) onDone(r.data);
    else setError(r.message);
  };

  if (guessing) {
    return (
      <StepFrame step="Profile" icon={<Spinner size={20} />} title="Finding your LinkedIn…"
                 lead={hasCv ? "We look at your CV and LinkedIn's public profiles. You confirm before anything is used."
                   : "We look for your name and city on LinkedIn's public profiles. You confirm before anything is used."}>
        <Card>
          <div className="flex items-center gap-3">
            <span className="size-11 animate-pulse rounded-full bg-surface-subtle" />
            <span className="flex flex-1 flex-col gap-1.5">
              <span className="h-3 w-32 animate-pulse rounded bg-surface-subtle" />
              <span className="h-2.5 w-48 animate-pulse rounded bg-surface-subtle" />
            </span>
          </div>
        </Card>
      </StepFrame>
    );
  }

  const chosen = candidates.find((c) => c.url === picked);
  const one = candidates.length === 1;
  const lead = !candidates.length ? "We couldn't find it. Paste your profile link, or carry on without."
    : candidates.every((c) => c.source === "cv") ? "We found it in your CV. If it's not right, paste yours below."
    : one ? "We found this one. If it's not you, paste your link below."
    : `We found ${candidates.length} that could be you. Pick yours, or paste your link below.`;
  const go = () => chosen ? save(true, chosen.url, chosen.source === "cv" ? "cv" : "picked") : save(true, url, "pasted");
  return (
    <StepFrame step="Profile" icon={<LinkIcon size={20} />}
               title={!candidates.length ? "Your LinkedIn profile" : one ? "Is this your LinkedIn?" : "Which LinkedIn is yours?"} lead={lead}
               footer={<>
                 <button type="button" disabled={busy || (!chosen && !url.trim())} onClick={() => void go()} className={primary}>
                   {busy ? <Spinner size={16} /> : "Continue"}
                 </button>
                 <button type="button" disabled={busy} onClick={() => void save(false, "", "pasted")} className={textButton}>
                   I&apos;m not on LinkedIn
                 </button>
               </>}>
      {!!candidates.length && (
        <div role="radiogroup" aria-label="LinkedIn profiles" className="flex flex-col gap-2.5">
          {candidates.map((c) => (
            <CandidateCard key={c.url} candidate={c} selected={c.url === picked} showMatch={!one}
                           onSelect={() => { setPicked(c.url === picked ? "" : c.url); setUrl(""); setError(""); }} />
          ))}
        </div>
      )}
      <Field label={candidates.length ? "Or paste your profile link" : "LinkedIn profile link"} value={url}
             onChange={(v) => { setUrl(v); if (v) setPicked(""); setError(""); }} autoComplete="url" />
      <Hint icon={<LockIcon size={15} />}>It stays private until we&apos;ve checked it&apos;s yours; only then can it show on your public page.</Hint>
      {error && <Notice tone="error">{error}</Notice>}
    </StepFrame>
  );
}

/** One LinkedIn match: tap the card to pick it; the link opens the profile to check. */
function CandidateCard({ candidate, selected, showMatch, onSelect }:
  { candidate: LinkedInCandidate; selected: boolean; showMatch: boolean; onSelect: () => void }) {
  return (
    <div role="radio" aria-checked={selected} tabIndex={0} onClick={onSelect}
         onKeyDown={(e) => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); onSelect(); } }}
         className={`flex cursor-pointer items-center gap-3 rounded-2xl border bg-surface-card p-4 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-blue ${
           selected ? "border-brand-blue bg-tint-selected ring-1 ring-brand-blue" : "border-border-subtle hover:border-border-control"}`}>
      <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-surface-subtle text-ink"><SiteBadge label="LinkedIn" /></span>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate text-[15px] font-medium text-ink">{candidate.name || "LinkedIn profile"}</span>
          {showMatch && candidate.match === "strong" && (
            <span className="shrink-0 rounded-pill bg-surface-subtle px-2 py-0.5 text-[11.5px] font-medium text-text-secondary">Best match</span>
          )}
        </span>
        {candidate.headline && <span className="line-clamp-2 text-[13px] text-text-secondary">{candidate.headline}</span>}
        <a href={candidate.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}
           className="inline-flex max-w-full items-center gap-1 text-[12.5px] text-text-muted no-underline hover:text-ink">
          <span className="truncate">{candidate.url.replace(/^https?:\/\/(www\.)?/, "")}</span><ExternalLinkIcon size={12} className="shrink-0" />
        </a>
      </span>
      <span aria-hidden className={`flex size-5 shrink-0 items-center justify-center rounded-full border-2 ${
        selected ? "border-brand-blue bg-brand-blue text-white" : "border-border-control"}`}>
        {selected && <CheckIcon size={12} />}
      </span>
    </div>
  );
}

/** The expert's own sites (owner, 2026-12-18), before the one search. */
function WebsitesStep({ expert, onDone }: { expert: Expert; onDone: (e: Expert) => void }) {
  const [links, setLinks] = useState<Link[]>(expert.onboarding?.websites ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const save = async () => {
    setBusy(true);
    const r = await call<Expert>("/api/me/expert/websites", json("PUT", { links }));
    setBusy(false);
    if (r.ok) onDone(r.data);
    else setError(r.message);
  };

  return (
    <StepFrame step="Profile" icon={<GlobeIcon size={20} />} title="Your websites"
               lead="Your clinic or practice page, personal site, articles. Optional - they help us find the right information."
               footer={<button type="button" disabled={busy} onClick={() => void save()} className={primary}>
                 {busy ? <Spinner size={16} /> : links.length ? "Continue" : "Skip"}
               </button>}>
      <LinkList links={links} onChange={setLinks} />
      <LinkAdder links={links} onChange={setLinks} placeholder="e.g. yourclinic.com" />
      {error && <Notice tone="error">{error}</Notice>}
    </StepFrame>
  );
}

/** The links, each with its address and a remove button. */
function LinkList({ links, onChange }: { links: Link[]; onChange: (links: Link[]) => void }) {
  if (!links.length) return null;
  return (
    <Card>
      {links.map((link, i) => (
        <div key={link.url} className={cn(i > 0 && "border-t border-border-subtle pt-3")}>
          <Row icon={<SiteBadge label={link.label} />} title={link.label}
               detail={<a href={link.url} target="_blank" rel="noreferrer" className="inline-flex max-w-full items-center gap-1 truncate text-text-secondary no-underline hover:text-ink">
                 <span className="truncate">{link.title || link.url.replace(/^https?:\/\/(www\.)?/, "")}</span><ExternalLinkIcon size={12} />
               </a>}
               end={<IconButton label={`Remove ${link.label}`} onClick={() => onChange(links.filter((x) => x.url !== link.url))}><CloseIcon size={16} /></IconButton>} />
        </div>
      ))}
    </Card>
  );
}

/** A box to add a link: "yourclinic.com" becomes https://yourclinic.com. */
function LinkAdder({ links, onChange, placeholder }: { links: Link[]; onChange: (links: Link[]) => void; placeholder: string }) {
  const [adding, setAdding] = useState("");
  const [error, setError] = useState("");
  const add = () => {
    let url = adding.trim();
    if (!url) return;
    if (!/^https?:\/\//i.test(url)) url = `https://${url}`;
    try {
      const host = new URL(url).hostname.replace(/^www\./, "");
      if (!host.includes(".")) throw new Error("no host");
      if (!links.some((l) => l.url === url)) {
        onChange([...links, { url, label: host.includes("linkedin.com") ? "LinkedIn" : host, title: "" }]);
      }
      setAdding("");
      setError("");
    } catch {
      setError("That doesn't look like a web address.");
    }
  };
  return (
    <>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); add(); }}>
        <label className="flex h-12 min-w-0 flex-1 items-center gap-2 rounded-xl border border-border-control bg-surface-card px-3.5 focus-within:border-ink">
          <GlobeIcon size={16} className="shrink-0 text-text-muted" />
          <input value={adding} onChange={(e) => { setAdding(e.target.value); setError(""); }} placeholder={placeholder}
                 aria-label="Add a link" className="min-w-0 flex-1 bg-transparent text-[15px] text-ink outline-none placeholder:text-text-muted" />
        </label>
        <button type="submit" disabled={!adding.trim()} className="inline-flex h-12 items-center gap-1.5 rounded-xl border border-border-control bg-surface-card px-4 text-[15px] font-medium text-ink hover:bg-surface-subtle disabled:text-text-muted">
          <PlusIcon size={16} />Add
        </button>
      </form>
      {error && <Notice tone="error">{error}</Notice>}
    </>
  );
}

// --- Name and city ------------------------------------------------------------------

function IdentityStep({ expert, onDone }: { expert: Expert; onDone: (e: Expert) => void }) {
  const [first, setFirst] = useState(expert.identity?.first_name ?? "");
  const [last, setLast] = useState(expert.identity?.last_name ?? "");
  const [city, setCity] = useState(expert.onboarding?.city ?? "");
  const [detected, setDetected] = useState(false);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // "Looks like you're in ...": the city from the IP (ipwho.is, as the sign-up's country code).
  useEffect(() => {
    if (city) return;
    let live = true;
    void fetch("https://ipwho.is/", { credentials: "omit" }).then((r) => r.json()).then((d: { city?: string }) => {
      if (live && d.city) { setCity(d.city); setDetected(true); }
    }).catch(() => {});
    return () => { live = false; };
  }, [city]);

  const name = `${first} ${last}`.trim();
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("") || "?";
  const ready = !!first.trim() && city.trim().length >= 2;

  const confirm = async () => {
    setBusy(true);
    const r = await call<Expert>("/api/me/expert/identity", json("PUT", { first_name: first.trim(), last_name: last.trim(), city: city.trim() }));
    setBusy(false);
    if (r.ok) onDone(r.data);
    else setError(r.message);
  };

  return (
    <StepFrame step="Profile" icon={<UserIcon size={20} />} title={editing ? "Your details" : "Is this you?"}
               lead={editing ? "This is how people will see you on Wi." : "We took this from your Google account and your Wi profile. Check it before people see it."}
               footer={<>
                 <button type="button" disabled={busy || !ready} onClick={() => void confirm()} className={primary}>
                   {busy ? <Spinner size={16} /> : "Confirm"}
                 </button>
                 {!editing && <button type="button" onClick={() => setEditing(true)} className={textButton}>Edit details</button>}
               </>}>
      {!editing ? (
        <Card>
          <div className="flex items-center gap-4">
            <Avatar url={expert.identity?.avatar_url ?? null} initials={initials} />
            <div className="flex min-w-0 flex-col gap-1">
              <span className="text-[13px] text-text-secondary">Nice to meet you,</span>
              <span className="truncate text-[22px] font-semibold leading-7 tracking-[-0.01em] text-ink">{name || "there"}</span>
              <span className="flex items-center gap-1.5 text-[14px] text-text-secondary">
                <MapPinIcon size={14} />
                {city ? <>{city}{detected && <span className="rounded-pill bg-surface-subtle px-2 py-0.5 text-[11.5px] font-medium">Auto-detected</span>}</>
                  : "Add your city"}
              </span>
            </div>
          </div>
        </Card>
      ) : (
        <Card>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="First name" value={first} onChange={setFirst} autoComplete="given-name" />
            <Field label="Last name" value={last} onChange={setLast} autoComplete="family-name" />
          </div>
          <Field label="City" value={city} onChange={(v) => { setCity(v); setDetected(false); }} autoComplete="address-level2" />
        </Card>
      )}
      {error && <Notice tone="error">{error}</Notice>}
    </StepFrame>
  );
}

// --- CV ---------------------------------------------------------------------------

function CvStep({ expert, onDone }: { expert: Expert; onDone: (e: Expert) => void }) {
  const given = expert.source?.kind === "resume" ? expert.source.file_name || "Your CV" : null;
  const [upload, setUpload] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const skip = async () => {
    setBusy(true);
    const r = await call<Expert>("/api/me/expert/cv/skip", json("POST"));
    setBusy(false);
    if (r.ok) onDone(r.data);
    else setError(r.message);
  };

  const choose = (f: File | undefined) => {
    setOver(false);
    if (!f) return;
    if (!/\.(pdf|docx)$/i.test(f.name)) return setError("Please choose a PDF or Word (.docx) file.");
    if (f.size > 5 * 1024 * 1024) return setError("That file is over 5 MB. Please choose a smaller one.");
    setError("");
    setFile(f);
  };

  const send = async () => {
    if (!file) return;
    setBusy(true);
    const form = new FormData();
    form.append("file", file);
    const r = await call<Expert>("/api/me/expert/source/resume", { method: "POST", body: form });
    setBusy(false);
    if (r.ok) onDone(r.data);
    else setError(r.message);
  };

  if (!upload && given) {
    // Back on this step after giving a CV: keep it (nothing changes), or give another.
    return (
      <StepFrame step="Profile" icon={<FileTextIcon size={20} />} title="Your CV or resume"
                 lead="Keep the one you gave us, or upload a different one.">
        <Choice icon={<CheckIcon size={18} />} title={`Keep ${given}`} detail="Nothing changes" onClick={() => onDone(expert)} />
        <Choice icon={<UploadIcon size={18} />} title="Upload a different CV" detail="PDF or Word, up to 5 MB" onClick={() => setUpload(true)} />
      </StepFrame>
    );
  }
  if (!upload) {
    return (
      <StepFrame step="Profile" icon={<FileTextIcon size={20} />} title="Do you have a CV or resume?"
                 lead="It helps us suggest your expertise. It's optional.">
        <Choice icon={<UploadIcon size={18} />} title="Yes, upload my CV" detail="PDF or Word, up to 5 MB" onClick={() => setUpload(true)} />
        <Choice icon={<ChevronRightIcon size={18} />} title="No, continue without" detail="We'll use your public profiles instead"
                onClick={() => void skip()} busy={busy} />
        {error && <Notice tone="error">{error}</Notice>}
      </StepFrame>
    );
  }
  return (
    <StepFrame step="Profile" icon={<UploadIcon size={20} />} title="Upload your CV or resume"
               footer={<>
                 <button type="button" disabled={busy || !file} onClick={() => void send()} className={primary}>
                   {busy ? <Spinner size={16} /> : "Continue"}
                 </button>
                 <button type="button" onClick={() => { setUpload(false); setFile(null); setError(""); }} className={textButton}>Cancel</button>
               </>}>
      {!file ? (
        <label onDragEnter={() => setOver(true)} onDragLeave={() => setOver(false)}
               className={cn("relative flex h-52 cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed text-center transition-colors",
                             over ? "border-ink bg-surface-subtle" : "border-border-control bg-surface-card hover:bg-surface-subtle")}>
          <span className="flex size-11 items-center justify-center rounded-full bg-surface-subtle text-ink"><UploadIcon size={20} /></span>
          <span className="text-[15px] font-medium text-ink">Drop your file here, or <span className="underline underline-offset-4">browse</span></span>
          <span className="caption text-text-muted">PDF or Word (.docx), up to 5 MB</span>
          <input type="file" accept=".pdf,.docx" aria-label="Choose your CV or resume file"
                 onChange={(e) => choose(e.target.files?.[0])} className="absolute inset-0 cursor-pointer opacity-0" />
        </label>
      ) : (
        <Card>
          <Row icon={<FileTextIcon size={18} />} title={file.name}
               detail={<span className="text-success-ink">Ready · {Math.max(1, Math.round(file.size / 1024))} KB</span>}
               end={<IconButton label="Remove file" onClick={() => setFile(null)}><CloseIcon size={16} /></IconButton>} />
        </Card>
      )}
      {error && <Notice tone="error">{error}</Notice>}
    </StepFrame>
  );
}

// --- About You enrichment ----------------------------------------------------------

function EnrichStep({ onDone }: { onDone: (e: Expert) => void }) {
  const tried = useRef(false);
  const [error, setError] = useState("");

  const run = useCallback(async () => {
    setError("");
    const r = await call<Expert>("/api/me/expert/about-you/enrich", json("POST"));
    if (r.ok) onDone(r.data);
    else setError(r.message);
  }, [onDone]);

  useEffect(() => {
    if (tried.current) return;
    tried.current = true;
    void run();
  }, [run]);

  return (
    <StepFrame step="Profile" icon={<SparkleIcon size={20} />} title="Looking you up…"
               lead="One search with everything you gave us - your name, city, CV, LinkedIn and websites. You'll review all of it next.">
      <Centre><Spinner size={24} className="text-text-muted" /></Centre>
      {error && <>
        <Notice tone="error">{error}</Notice>
        <button type="button" onClick={() => void run()} className={primary}>Try again</button>
      </>}
    </StepFrame>
  );
}

const lines = (values: string[]) => values.join("\n");
const list = (value: string) => value.split("\n").map((x) => x.trim()).filter(Boolean);

function AboutYouStep({ expert, onDone }: { expert: Expert; onDone: (e: Expert) => void }) {
  const found = expert.about_you?.details;
  const [summary, setSummary] = useState(found?.summary ?? expert.about_you?.answer ?? "");
  const [headline, setHeadline] = useState(found?.headline ?? "");
  const [location, setLocation] = useState(found?.location ?? "");
  const [experience, setExperience] = useState(lines(found?.experience ?? []));
  const [education, setEducation] = useState(lines(found?.education ?? []));
  const [skills, setSkills] = useState(lines(found?.skills ?? []));
  const [certifications, setCertifications] = useState(lines(found?.certifications ?? []));
  // The links are reviewed here too (owner, 2026-12-18): what they kept before, else the
  // expert's own sites, what the search found and the profiles in About You, once each.
  const ob = expert.onboarding;
  const [links, setLinks] = useState<Link[]>(() => {
    const all = ob?.links_reviewed ? ob.links : [...(ob?.links_found ?? []), ...(found?.public_profiles ?? [])];
    return all.filter((l, i) => all.findIndex((x) => x.url === l.url) === i);
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const approve = async () => {
    setBusy(true);
    setError("");
    const kept = await call<Expert>("/api/me/expert/links", json("PUT", { links }));
    const r = kept.ok ? await call<Expert>("/api/me/expert/about-you/enriched", json("PUT", {
      summary: summary.trim(), headline: headline.trim(), location: location.trim(), experience: list(experience),
      education: list(education), skills: list(skills), certifications: list(certifications), public_profiles: links,
    })) : kept;
    setBusy(false);
    if (r.ok) onDone(r.data);
    else setError(r.message);
  };

  return (
    <StepFrame step="Profile" icon={<UserIcon size={20} />} title="Review your About You"
               lead="We put this together from what you shared and public sources. Edit anything, including the links, then approve it."
               footer={<button type="button" disabled={busy} onClick={() => void approve()} className={primary}>
                 {busy ? <Spinner size={16} /> : "Approve and continue"}
               </button>}>
      <Card title="Professional overview">
        <Field label="Headline" value={headline} onChange={setHeadline} autoComplete="organization-title" />
        <Field label="Location" value={location} onChange={setLocation} autoComplete="address-level2" />
        <Area label="Summary" value={summary} onChange={setSummary} rows={5} />
      </Card>
      <Card title="Professional details">
        <Area label="Experience (one item per line)" value={experience} onChange={setExperience} rows={5} />
        <Area label="Education (one item per line)" value={education} onChange={setEducation} rows={4} />
        <Area label="Skills (one per line)" value={skills} onChange={setSkills} rows={5} />
        <Area label="Certifications (one per line)" value={certifications} onChange={setCertifications} rows={3} />
      </Card>
      <Card title="Links">
        <p className="m-0 text-[13px] leading-5 text-text-secondary">Your sites and what we found. Remove anything that isn&apos;t you, or add more.</p>
      </Card>
      <LinkList links={links} onChange={setLinks} />
      <LinkAdder links={links} onChange={setLinks} placeholder="Add a link, e.g. your website" />
      <Hint icon={<ShieldCheckIcon size={15} />}>Only the version you approve is used to create your expert profile.</Hint>
      {error && <Notice tone="error">{error}</Notice>}
    </StepFrame>
  );
}

// --- Expertise --------------------------------------------------------------------

function ExpertiseStep({ expert, onDone }: { expert: Expert; onDone: (e: Expert) => void }) {
  const asked = useRef(false);
  // Every area stays listed, unticked ones too, so going Back can tick one again.
  const initial = expert.expertises.filter((e) => e.status !== "not_me");
  const [items, setItems] = useState<Expertise[]>(expert.expertises);
  const [own, setOwn] = useState("");
  const [adding, setAdding] = useState(false);
  const [thinking, setThinking] = useState(!expert.expertises.length);
  // Suggestions start ticked: untick what isn't you.
  const [chosen, setChosen] = useState<Set<string>>(() => new Set(initial.map((e) => e.expertise)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // The AI's suggestions: a profile from the CV and the kept links, then the expertise.
  useEffect(() => {
    if (!thinking || asked.current) return;
    asked.current = true;
    void (async () => {
      const profile = await call<Expert>("/api/me/expert/ai/profile", json("POST"));
      const r = profile.ok ? await call<Expert>("/api/me/expert/ai/expertises", json("POST")) : profile;
      if (r.ok) {
        const found = r.data.expertises.filter((e) => e.status !== "not_me");
        setItems(r.data.expertises);
        setChosen(new Set(found.map((e) => e.expertise)));
      } else setError(r.message);
      setThinking(false);
    })();
  }, [thinking]);

  const save = async () => {
    setBusy(true);
    let last: Expert | null = null;
    for (const item of items) {
      const r = await call<Expert>(`/api/me/expert/expertises/${encodeURIComponent(item.expertise)}`,
                                   json("PATCH", { status: chosen.has(item.expertise) ? "confirmed" : "not_me" }));
      if (!r.ok) { setBusy(false); return setError(r.message); }
      last = r.data;
    }
    setBusy(false);
    if (last) onDone(last);
  };

  // An area of their own (owner, 2026-12-18): kept as they wrote it, ticked.
  const addOwn = async () => {
    const title = own.trim();
    if (title.length < 2) return;
    setAdding(true);
    setError("");
    const r = await call<Expert>("/api/me/expert/expertises", json("POST", { title }));
    setAdding(false);
    if (!r.ok) return setError(r.message);
    const added = r.data.expertises.find((e) => e.title === title.replace(/\s+/g, " ")) ?? null;
    setItems((current) => [...current.filter((e) => !r.data.expertises.some((x) => x.expertise === e.expertise)), ...r.data.expertises]
      .filter((e, i, all) => all.findIndex((x) => x.expertise === e.expertise) === i));
    if (added) setChosen((c) => new Set(c).add(added.expertise));
    setOwn("");
  };

  if (thinking) {
    return (
      <StepFrame step="Expertise" icon={<SparkleIcon size={20} />} title="Finding your expertise…"
                 lead="From your CV and the links you kept. This takes a few seconds.">
        <Centre><Spinner size={24} className="text-text-muted" /></Centre>
      </StepFrame>
    );
  }
  return (
    <StepFrame step="Expertise" icon={<SparkleIcon size={20} />} title="Confirm your expertise"
               lead="We suggested these from your profile. Keep the ones you offer guidance on, untick the rest, or add your own."
               footer={<>
                 <button type="button" disabled={busy || !chosen.size} onClick={() => void save()} className={primary}>
                   {busy ? <Spinner size={16} /> : chosen.size ? `Continue with ${chosen.size} area${chosen.size === 1 ? "" : "s"}` : "Select at least one area"}
                 </button>
               </>}>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex flex-col gap-2.5">
        {items.map((item) => {
          const on = chosen.has(item.expertise);
          return (
            <button key={item.expertise} type="button" role="checkbox" aria-checked={on}
                    onClick={() => setChosen((s) => { const n = new Set(s); if (on) n.delete(item.expertise); else n.add(item.expertise); return n; })}
                    className={cn("flex min-h-[60px] items-center gap-3.5 rounded-2xl border bg-surface-card px-4 text-left transition-colors",
                                  on ? "border-brand-blue bg-tint-selected" : "border-border-subtle hover:border-border-control")}>
              <span className={cn("flex size-[22px] shrink-0 items-center justify-center rounded-md border-[1.5px] transition-colors",
                                  on ? "border-brand-blue bg-brand-blue text-white" : "border-border-control bg-surface-card")}>
                {on && <CheckIcon size={14} />}
              </span>
              <span className="flex-1 text-[15px] font-medium text-ink">{item.title}</span>
              {item.status === "proposed" && (
                <span className="rounded-pill bg-surface-subtle px-2 py-0.5 text-[11.5px] font-medium text-text-secondary">Suggested</span>
              )}
            </button>
          );
        })}
        {!items.length && !error && <Notice tone="info">We couldn&apos;t suggest any yet. Add your own below.</Notice>}
      </div>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void addOwn(); }}>
        <label className="flex h-12 min-w-0 flex-1 items-center gap-2 rounded-xl border border-border-control bg-surface-card px-3.5 focus-within:border-ink">
          <PlusIcon size={16} className="shrink-0 text-text-muted" />
          <input value={own} maxLength={60} onChange={(e) => { setOwn(e.target.value); setError(""); }} placeholder="Add your own, e.g. Child nutrition"
                 aria-label="Add an area of expertise" className="min-w-0 flex-1 bg-transparent text-[15px] text-ink outline-none placeholder:text-text-muted" />
        </label>
        <button type="submit" disabled={adding || own.trim().length < 2} className="inline-flex h-12 items-center gap-1.5 rounded-xl border border-border-control bg-surface-card px-4 text-[15px] font-medium text-ink hover:bg-surface-subtle disabled:text-text-muted">
          {adding ? <Spinner size={16} /> : "Add"}
        </button>
      </form>
    </StepFrame>
  );
}

// --- Terms and done -----------------------------------------------------------------

function TermsStep({ onDone }: { onDone: (e: Expert) => void }) {
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const signUp = async () => {
    setBusy(true);
    const terms = await call<Expert>("/api/me/expert/consents", json("POST", { kind: "terms", version: TERMS_VERSION }));
    const privacy = terms.ok ? await call<Expert>("/api/me/expert/consents", json("POST", { kind: "privacy_notice", version: TERMS_VERSION })) : terms;
    const done = privacy.ok ? await call<Expert>("/api/me/expert/complete", json("POST")) : privacy;
    setBusy(false);
    if (done.ok) onDone(done.data);
    else setError(done.message);
  };

  return (
    <StepFrame step="Expertise" icon={<ShieldCheckIcon size={20} />} title="One last thing"
               lead="Please read these before you sign up."
               footer={<button type="button" disabled={busy || !accepted} onClick={() => void signUp()} className={primary}>
                 {busy ? <Spinner size={16} /> : "Sign up as an expert"}
               </button>}>
      <Card>
        <DocLink href={TERMS_URL} title="Terms & Conditions" detail="How Wi works for experts" />
        <Divider />
        <DocLink href={PRIVACY_URL} title="Privacy Notice" detail="What we keep and why" />
      </Card>
      <label className="flex cursor-pointer items-start gap-3 rounded-2xl border border-border-subtle bg-surface-card p-4 text-[15px] leading-6 text-ink">
        <span className={cn("mt-0.5 flex size-[22px] shrink-0 items-center justify-center rounded-md border-[1.5px]",
                            accepted ? "border-brand-blue bg-brand-blue text-white" : "border-border-control")}>
          {accepted && <CheckIcon size={14} />}
        </span>
        <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} className="sr-only" />
        I accept the Terms &amp; Conditions and have read the Privacy Notice
      </label>
      <Hint icon={<LockIcon size={15} />}>Signing up creates your expert account. Checking your credentials and publishing your profile are separate steps.</Hint>
      {error && <Notice tone="error">{error}</Notice>}
    </StepFrame>
  );
}

function FinishStep({ onDone }: { onDone: (e: Expert) => void }) {
  const tried = useRef(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (tried.current) return;
    tried.current = true;
    void call<Expert>("/api/me/expert/complete", json("POST")).then((r) => (r.ok ? onDone(r.data) : setError(r.message)));
  }, [onDone]);
  return error ? <Notice tone="error">{error}</Notice> : <Centre><Spinner size={22} className="text-text-muted" /></Centre>;
}

// --- Parts ------------------------------------------------------------------------

export function Card({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 rounded-2xl border border-border-subtle bg-surface-card p-4 sm:p-5">
      {title && <h2 className="m-0 text-[13px] font-semibold uppercase tracking-[0.04em] text-text-muted">{title}</h2>}
      {children}
    </div>
  );
}

export function Row({ icon, title, detail, end }: { icon: ReactNode; title: ReactNode; detail?: ReactNode; end?: ReactNode }) {
  return (
    <div className="flex items-center gap-3">
      <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-surface-subtle text-ink">{icon}</span>
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-[15px] font-medium text-ink">{title}</span>
        {detail && <span className="min-w-0 truncate text-[13px] text-text-secondary">{detail}</span>}
      </span>
      {end}
    </div>
  );
}

function Choice({ icon, title, detail, onClick, busy }: { icon: ReactNode; title: string; detail: string; onClick: () => void; busy?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={busy}
            className="flex min-h-[72px] items-center gap-3.5 rounded-2xl border border-border-subtle bg-surface-card px-4 text-left transition-colors hover:border-brand-blue disabled:opacity-60">
      <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-surface-subtle text-ink">{busy ? <Spinner size={16} /> : icon}</span>
      <span className="flex flex-1 flex-col">
        <span className="text-[15px] font-medium text-ink">{title}</span>
        <span className="text-[13px] text-text-secondary">{detail}</span>
      </span>
      <ChevronRightIcon size={18} className="text-text-muted" />
    </button>
  );
}

function DocLink({ href, title, detail }: { href: string; title: string; detail: string }) {
  return (
    <a href={href} target="_blank" rel="noreferrer" className="no-underline">
      <Row icon={<FileTextIcon size={18} />} title={title} detail={detail} end={<ExternalLinkIcon size={16} className="text-text-muted" />} />
    </a>
  );
}

function SiteBadge({ label }: { label: string }) {
  const known: Record<string, string> = { LinkedIn: "in", Medium: "M", GitHub: "GH", X: "X", YouTube: "▶" };
  return <span className="text-[13px] font-bold">{known[label] ?? label.slice(0, 1).toUpperCase()}</span>;
}

function IconButton({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-label={label} onClick={onClick}
            className="flex size-9 shrink-0 items-center justify-center rounded-lg text-text-muted hover:bg-surface-subtle hover:text-ink">
      {children}
    </button>
  );
}

export function Check() {
  return <span className="flex size-6 items-center justify-center rounded-full bg-success text-white"><CheckIcon size={14} /></span>;
}

function Divider() {
  return <div className="h-px bg-border-subtle" />;
}

export function Hint({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <p className="m-0 flex gap-2.5 rounded-xl bg-surface-subtle px-4 py-3 text-[13px] leading-5 text-text-secondary">
      <span className="mt-0.5 shrink-0 text-text-muted">{icon}</span>{children}
    </p>
  );
}

export function Notice({ tone, children }: { tone: "error" | "info"; children: ReactNode }) {
  return (
    <p role={tone === "error" ? "alert" : undefined}
       className={cn("m-0 rounded-xl px-4 py-3 text-[14px] leading-5", tone === "error" ? "bg-warning-tint text-danger-text" : "bg-surface-subtle text-text-secondary")}>
      {children}
    </p>
  );
}

function Centre({ children }: { children: ReactNode }) {
  return <div className="flex min-h-[40vh] flex-col items-center justify-center gap-3 text-center">{children}</div>;
}

function Field({ label, value, onChange, autoComplete }: { label: string; value: string; onChange: (v: string) => void; autoComplete: string }) {
  return (
    <label className="flex flex-col gap-1.5 text-[13px] font-medium text-text-secondary">
      {label}
      <input value={value} onChange={(e) => onChange(e.target.value)} autoComplete={autoComplete}
             className="h-12 rounded-xl border border-border-control bg-surface-card px-3.5 text-[15px] font-normal text-ink outline-none focus:border-ink" />
    </label>
  );
}

function Area({ label, value, onChange, rows }: { label: string; value: string; onChange: (v: string) => void; rows: number }) {
  return (
    <label className="flex flex-col gap-1.5 text-[13px] font-medium text-text-secondary">
      {label}
      <textarea value={value} onChange={(e) => onChange(e.target.value)} rows={rows}
                className="resize-y rounded-xl border border-border-control bg-surface-card px-3.5 py-3 text-[15px] font-normal leading-6 text-ink outline-none focus:border-ink" />
    </label>
  );
}

function Avatar({ url, initials }: { url: string | null; initials: string }) {
  if (url) {
    // eslint-disable-next-line @next/next/no-img-element -- a Google photo URL
    return <img src={url} alt="" width={72} height={72} referrerPolicy="no-referrer" className="size-[72px] shrink-0 rounded-full object-cover ring-4 ring-surface-subtle" />;
  }
  return (
    <span aria-hidden="true" className="flex size-[72px] shrink-0 items-center justify-center rounded-full bg-ink text-[24px] font-semibold text-surface-card ring-4 ring-surface-subtle">
      {initials}
    </span>
  );
}
