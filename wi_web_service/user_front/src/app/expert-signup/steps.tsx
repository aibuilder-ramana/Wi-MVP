"use client";
// Expert sign-up after the number is verified (onboarding v3, the "Wi Expert
// Onboarding" canvas; owner 2026-12-16), in this app's look. The server says
// which step is next (wi_expert expert_onboarding/state.py _next_action_v3):
// Google -> name and city -> CV or not -> links -> expertise -> terms -> done.
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { CheckIcon, CloseIcon, PlusIcon, Spinner, cn } from "@/components/ui";
import { primary } from "@/components/wi/PhoneField";

const DASHBOARD = "/experts/me";
const TERMS_VERSION = "2026-12-01";      // wi_expert expert_onboarding/rules.py CURRENT_CONSENTS
const TERMS_URL = "https://getwi.app/terms.html";
const PRIVACY_URL = "https://getwi.app/privacy-policy.html";

type Link = { url: string; label: string; title: string };
type Expertise = { expertise: string; title: string; status: "proposed" | "confirmed" | "not_me" };
export type Expert = {
  next_action: string;
  identity: { first_name: string; last_name: string | null; avatar_url: string | null } | null;
  source: { kind: string; file_name: string | null } | null;
  onboarding: { city: string; identity_confirmed: boolean; cv_skipped: boolean; links_found: Link[]; links: Link[];
                links_reviewed: boolean } | null;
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

  const update = (next: Expert) => setExpert(next);
  const done = !!expert && (expert.next_action === "none" || expert.lifecycle !== "onboarding");
  useEffect(() => {
    if (done) go(DASHBOARD);           // signed up: the expert dashboard
  }, [done]);

  if (loading) return <Centre><Spinner size={22} className="text-text-muted" /></Centre>;
  if (error) return <Notice tone="error">{error}</Notice>;
  if (!expert) return <GoogleStep result={google} onDone={() => { setLoading(true); void load(); }} />;
  if (done) return <Centre><Spinner size={22} className="text-text-muted" /></Centre>;
  switch (expert.next_action) {
    case "confirm_identity": return <IdentityStep expert={expert} onDone={update} />;
    case "add_cv": return <CvStep onDone={update} />;
    case "review_links": return <LinksStep expert={expert} onDone={update} />;
    case "choose_expertise": return <ExpertiseStep expert={expert} onDone={update} />;
    case "accept_terms": return <TermsStep onDone={update} />;
    case "complete": return <FinishStep onDone={update} />;
    default: return <Notice tone="error">This step isn&apos;t ready yet. Please try again later.</Notice>;
  }
}

export function stepOf(action: string | null): number {
  // The canvas's four: Verify, Profile (Google, name, CV, links), Expertise (+ terms).
  if (!action) return 2;
  if (["choose_expertise", "accept_terms", "complete"].includes(action)) return 3;
  return 2;
}

// --- Google -----------------------------------------------------------------------

type Connected = { connected: boolean; email?: string; ready?: boolean };

function GoogleStep({ result, onDone }: { result: string | null; onDone: () => void }) {
  const tz = typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : "";
  const href = `/auth/expert-google?${new URLSearchParams({ tz: tz || "" }).toString()}`;
  // One Google account serves both sides (owner, 2026-12-17): already connected as a user? Use it.
  const [connected, setConnected] = useState<Connected | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    void call<Connected>("/auth/expert-google/connected").then((r) => setConnected(r.ok ? r.data : { connected: false }));
  }, []);
  const takeConnected = async () => {
    setBusy(true);
    const r = await call<{ status: string }>("/auth/expert-google/use-connected", json("POST", { tz }));
    setBusy(false);
    if (r.ok) onDone();
    else setError(r.message);
  };
  if (!connected) return <Centre><Spinner size={22} className="text-text-muted" /></Centre>;
  if (connected.connected && connected.ready) {
    return (
      <>
        <Heading title="Use your Google account" lead="It's already connected to Wi. The same account serves you as an expert." />
        <Card><Reason title={connected.email ?? "Google"} detail="Gmail and Calendar, as connected" /></Card>
        {error && <Notice tone="error">{error}</Notice>}
        <button type="button" disabled={busy} onClick={() => void takeConnected()} className={primary}>
          {busy ? <Spinner size={16} /> : `Continue with ${connected.email ?? "Google"}`}
        </button>
      </>
    );
  }
  return (
    <>
      <Heading title="Connect your Google account"
               lead={connected.connected ? `We'll add Calendar to ${connected.email}, for your consultations.` : undefined} />
      {result && result !== "ok" && (
        <Notice tone="error">
          <strong className="font-semibold">Google isn&apos;t connected yet.</strong>{" "}
          {result === "denied" ? "You need to connect Google to continue. Please try again and allow access."
            : "That didn't work. Please try again."}
        </Notice>
      )}
      <Card>
        <h2 className="m-0 text-[14px] font-semibold text-ink">What we&apos;ll ask for, and why</h2>
        <Reason title="Gmail" detail="Send you reminders" />
        <Reason title="Calendar" detail="When you're free for consultations" />
      </Card>
      <Note>Your Google data stays private. We only use it for the reasons above.</Note>
      <a href={href} className={cn(primary, "no-underline hover:text-surface-card")}>Connect Google</a>
    </>
  );
}

function Reason({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="flex items-center gap-3">
      <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-surface-subtle text-[13px] font-semibold text-text-secondary">
        {title[0]}
      </span>
      <span className="flex flex-col">
        <span className="text-[15px] font-medium text-ink">{title}</span>
        <span className="text-[13px] text-text-secondary">{detail}</span>
      </span>
    </div>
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
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("") || "You";
  const ready = !!first.trim() && city.trim().length >= 2;

  const confirm = async () => {
    setBusy(true);
    const r = await call<Expert>("/api/me/expert/identity", json("PUT", { first_name: first.trim(), last_name: last.trim(), city: city.trim() }));
    setBusy(false);
    if (r.ok) onDone(r.data);
    else setError(r.message);
  };

  return (
    <>
      {!editing ? (
        <div className="flex items-center justify-between gap-5">
          <h1 className="m-0 min-w-0 text-[30px] font-semibold leading-9 tracking-[-0.01em] text-ink">
            <span className="mb-1 block text-base font-normal text-text-secondary">Nice to meet you,</span>
            {name || "there"}
          </h1>
          <Avatar url={expert.identity?.avatar_url ?? null} initials={initials} />
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          <Field label="First name" value={first} onChange={setFirst} autoComplete="given-name" />
          <Field label="Last name" value={last} onChange={setLast} autoComplete="family-name" />
          <Field label="City" value={city} onChange={(v) => { setCity(v); setDetected(false); }} autoComplete="address-level2" />
        </div>
      )}
      {!editing && (
        <p className="m-0 text-[17px] leading-7 text-text-secondary">
          {city ? <>{detected ? "Looks like you're in" : "You're in"} <strong className="font-semibold text-ink">{city}</strong></>
            : "Add your city so people near you can find you."}
        </p>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      <button type="button" disabled={busy || !ready} onClick={() => void confirm()} className={primary}>
        {busy ? <Spinner size={16} /> : "Confirm"}
      </button>
      {!editing && (
        <button type="button" onClick={() => setEditing(true)} className="self-center text-sm font-medium text-ink underline underline-offset-2">
          Edit details
        </button>
      )}
    </>
  );
}

// --- CV ---------------------------------------------------------------------------

function CvStep({ onDone }: { onDone: (e: Expert) => void }) {
  const [upload, setUpload] = useState(false);
  const [file, setFile] = useState<File | null>(null);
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

  if (!upload) {
    return (
      <>
        <Heading title="Do you have a CV / resume to upload?" lead="It helps us suggest your expertise." />
        {error && <Notice tone="error">{error}</Notice>}
        <button type="button" onClick={() => setUpload(true)} className={primary}>Yes</button>
        <button type="button" disabled={busy} onClick={() => void skip()}
                className="inline-flex h-12 w-full items-center justify-center rounded-xl border border-border-control bg-surface-card text-[15px] font-medium text-ink hover:bg-surface-subtle">
          {busy ? <Spinner size={16} /> : "No"}
        </button>
      </>
    );
  }
  return (
    <>
      <Heading title="Upload your CV / resume" />
      {!file ? (
        <label className="relative flex h-56 cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-border-control bg-surface-card text-center hover:bg-surface-subtle">
          <span className="text-[16px] font-medium text-ink">Drag and drop your file here</span>
          <span className="text-[14px] text-text-secondary">or <span className="font-medium text-ink underline">choose a file</span></span>
          <span className="caption text-text-muted">PDF or Word, up to 5 MB</span>
          <input type="file" accept=".pdf,.docx" aria-label="Choose your CV or resume file"
                 onChange={(e) => choose(e.target.files?.[0])} className="absolute inset-0 cursor-pointer opacity-0" />
        </label>
      ) : (
        <Card>
          <div className="flex items-center gap-3">
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="truncate text-[15px] font-medium text-ink">{file.name}</span>
              <span className="text-[13px] text-success-ink">Ready · {Math.max(1, Math.round(file.size / 1024))} KB</span>
            </span>
            <button type="button" aria-label="Remove file" onClick={() => setFile(null)}
                    className="flex size-9 items-center justify-center rounded-lg text-text-secondary hover:bg-surface-subtle">
              <CloseIcon size={16} />
            </button>
          </div>
        </Card>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      <button type="button" disabled={busy || !file} onClick={() => void send()} className={primary}>
        {busy ? <Spinner size={16} /> : "Continue"}
      </button>
      <button type="button" onClick={() => { setUpload(false); setFile(null); setError(""); }}
              className="self-center text-sm font-medium text-ink underline underline-offset-2">
        Back
      </button>
    </>
  );
}

// --- Links ------------------------------------------------------------------------

function LinksStep({ expert, onDone }: { expert: Expert; onDone: (e: Expert) => void }) {
  const searched = useRef(false);
  const [searching, setSearching] = useState(!(expert.onboarding?.links_found?.length));
  const [links, setLinks] = useState<Link[]>(expert.onboarding?.links_found ?? []);
  const [adding, setAdding] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // "Looking for your public profiles...": once, when there are none found yet.
  useEffect(() => {
    if (!searching || searched.current) return;
    searched.current = true;
    void call<Expert>("/api/me/expert/links/search", json("POST")).then((r) => {
      if (r.ok) setLinks(r.data.onboarding?.links_found ?? []);
      setSearching(false);
    });
  }, [searching]);

  const add = () => {
    let url = adding.trim();
    if (!url) return;
    if (!/^https?:\/\//i.test(url)) url = `https://${url}`;
    try {
      const host = new URL(url).hostname.replace(/^www\./, "");
      if (!host.includes(".")) throw new Error("no host");
      setLinks((l) => [...l, { url, label: host, title: "" }]);
      setAdding("");
      setError("");
    } catch {
      setError("That doesn't look like a web address");
    }
  };

  const save = async () => {
    setBusy(true);
    const r = await call<Expert>("/api/me/expert/links", json("PUT", { links }));
    setBusy(false);
    if (r.ok) onDone(r.data);
    else setError(r.message);
  };

  if (searching) {
    return (
      <Centre>
        <Spinner size={26} className="text-text-muted" />
        <h1 className="m-0 text-[22px] font-semibold text-ink">Looking for your public profiles…</h1>
        <p className="m-0 text-[15px] text-text-secondary">This saves you pasting links. We only look at public pages.</p>
      </Centre>
    );
  }
  return (
    <>
      <Heading title={links.length ? "Here's what we found" : "Where can people find you?"}
               lead={links.length ? "These came from a public search. Remove any that aren't right, or add more."
                 : "We don't have any links for you yet. Add one below, or carry on without."} />
      {!!links.length && (
        <Card>
          {links.map((link, i) => (
            <div key={link.url} className={cn("flex items-center gap-3", i > 0 && "border-t border-border-subtle pt-3")}>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="text-[15px] font-medium text-ink">{link.label}</span>
                <a href={link.url} target="_blank" rel="noreferrer" className="truncate text-[13px] text-text-secondary">
                  {link.title || link.url}
                </a>
              </span>
              <button type="button" aria-label={`Remove ${link.label}`} onClick={() => setLinks((l) => l.filter((x) => x.url !== link.url))}
                      className="flex size-9 items-center justify-center rounded-lg text-text-secondary hover:bg-surface-subtle">
                <CloseIcon size={16} />
              </button>
            </div>
          ))}
        </Card>
      )}
      <div className="flex gap-2">
        <input value={adding} onChange={(e) => setAdding(e.target.value)} placeholder="Add a link"
               onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} aria-label="Add a link"
               className="h-12 min-w-0 flex-1 rounded-xl border border-border-control bg-surface-card px-3.5 text-[15px] text-ink outline-none focus:border-ink" />
        <button type="button" onClick={add} aria-label="Add"
                className="flex h-12 items-center gap-1.5 rounded-xl border border-border-control bg-surface-card px-4 text-[15px] font-medium text-ink hover:bg-surface-subtle">
          <PlusIcon size={16} />Add
        </button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      <button type="button" disabled={busy} onClick={() => void save()} className={primary}>
        {busy ? <Spinner size={16} /> : "Continue"}
      </button>
    </>
  );
}

// --- Expertise --------------------------------------------------------------------

function ExpertiseStep({ expert, onDone }: { expert: Expert; onDone: (e: Expert) => void }) {
  const asked = useRef(false);
  const [items, setItems] = useState<Expertise[]>(expert.expertises.filter((e) => e.status !== "not_me"));
  const [thinking, setThinking] = useState(!expert.expertises.length);
  const [chosen, setChosen] = useState<Set<string>>(() => new Set(expert.expertises.filter((e) => e.status === "confirmed").map((e) => e.expertise)));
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
        setItems(found);
        setChosen(new Set(found.map((e) => e.expertise)));    // all ticked: untick what isn't you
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

  if (thinking) {
    return (
      <Centre>
        <Spinner size={26} className="text-text-muted" />
        <h1 className="m-0 text-[22px] font-semibold text-ink">Finding your expertise…</h1>
        <p className="m-0 text-[15px] text-text-secondary">From your CV and the links you kept.</p>
      </Centre>
    );
  }
  return (
    <>
      <span className="self-start rounded-pill bg-surface-subtle px-2.5 py-1 text-[12px] font-medium text-text-secondary">Suggested for you</span>
      <Heading title="Select your expertise areas" lead="We found these from your profile. Confirm the ones you want to offer guidance on." />
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex flex-col gap-2">
        {items.map((item) => {
          const on = chosen.has(item.expertise);
          return (
            <button key={item.expertise} type="button" role="checkbox" aria-checked={on}
                    onClick={() => setChosen((s) => { const n = new Set(s); if (on) n.delete(item.expertise); else n.add(item.expertise); return n; })}
                    className={cn("flex min-h-14 items-center gap-3 rounded-xl border px-4 text-left text-[15px] font-medium text-ink",
                                  on ? "border-ink bg-surface-card" : "border-border-control bg-surface-card hover:bg-surface-subtle")}>
              <span className={cn("flex size-5 shrink-0 items-center justify-center rounded-md border",
                                  on ? "border-ink bg-ink text-surface-card" : "border-border-control")}>
                {on && <CheckIcon size={13} />}
              </span>
              {item.title}
            </button>
          );
        })}
        {!items.length && !error && <Notice tone="info">We couldn&apos;t suggest any yet. Go back and add a CV or a link.</Notice>}
      </div>
      <button type="button" disabled={busy || !chosen.size} onClick={() => void save()} className={primary}>
        {busy ? <Spinner size={16} /> : "Continue"}
      </button>
      {!chosen.size && <p className="caption m-0 text-center text-text-muted">Select at least one area</p>}
    </>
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
    <>
      <Heading title="One last thing" lead="Please read these before you sign up." />
      <Card>
        <a href={TERMS_URL} target="_blank" rel="noreferrer" className="text-[15px] font-medium text-ink underline underline-offset-2">Terms &amp; Conditions</a>
        <a href={PRIVACY_URL} target="_blank" rel="noreferrer" className="text-[15px] font-medium text-ink underline underline-offset-2">Privacy Notice</a>
      </Card>
      <label className="flex cursor-pointer items-start gap-3 text-[15px] leading-6 text-ink">
        <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} className="mt-1 size-4 accent-[var(--ink)]" />
        I accept the Terms &amp; Conditions and have read the Privacy Notice
      </label>
      <p className="caption m-0 text-text-muted">Signing up creates your expert account. Checking your credentials and publishing your profile are separate steps.</p>
      {error && <Notice tone="error">{error}</Notice>}
      <button type="button" disabled={busy || !accepted} onClick={() => void signUp()} className={primary}>
        {busy ? <Spinner size={16} /> : "Sign up to Wi"}
      </button>
    </>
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

function Heading({ title, lead }: { title: string; lead?: string }) {
  return (
    <div className="flex flex-col gap-2">
      <h1 className="m-0 text-[26px] font-semibold leading-8 tracking-[-0.01em] text-ink">{title}</h1>
      {lead && <p className="m-0 text-[15px] leading-6 text-text-secondary">{lead}</p>}
    </div>
  );
}

function Card({ children }: { children: ReactNode }) {
  return <div className="flex flex-col gap-3 rounded-2xl border border-border-subtle bg-surface-card p-5">{children}</div>;
}

function Note({ children }: { children: ReactNode }) {
  return <p className="m-0 rounded-xl bg-surface-subtle px-4 py-3 text-[13px] leading-5 text-text-secondary">{children}</p>;
}

function Notice({ tone, children }: { tone: "error" | "info"; children: ReactNode }) {
  return (
    <p role={tone === "error" ? "alert" : undefined}
       className={cn("m-0 rounded-xl px-4 py-3 text-[14px] leading-5", tone === "error" ? "bg-warning-tint text-danger-text" : "bg-surface-subtle text-text-secondary")}>
      {children}
    </p>
  );
}

function Centre({ children }: { children: ReactNode }) {
  return <div className="flex min-h-[50vh] flex-col items-center justify-center gap-3 text-center">{children}</div>;
}

function Field({ label, value, onChange, autoComplete }: { label: string; value: string; onChange: (v: string) => void; autoComplete: string }) {
  return (
    <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
      {label}
      <input value={value} onChange={(e) => onChange(e.target.value)} autoComplete={autoComplete}
             className="h-12 rounded-xl border border-border-control bg-surface-card px-3.5 text-[15px] font-normal text-ink outline-none focus:border-ink" />
    </label>
  );
}

function Avatar({ url, initials }: { url: string | null; initials: string }) {
  if (url) {
    // eslint-disable-next-line @next/next/no-img-element -- a Google photo URL
    return <img src={url} alt="" width={88} height={88} referrerPolicy="no-referrer" className="size-[88px] shrink-0 rounded-pill object-cover" />;
  }
  return (
    <span aria-hidden="true" className="flex size-[88px] shrink-0 items-center justify-center rounded-pill bg-surface-subtle text-[30px] font-semibold text-text-secondary">
      {initials}
    </span>
  );
}
