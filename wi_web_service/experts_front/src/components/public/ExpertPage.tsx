"use client";
// The expert's public page body, served at /@<handle>. Owner, 2026-12-29: "change the UI of
// the public page for experts" - one calm, professional layout on every screen, in the style
// of the expert's own Profile (components/app/ProfileView.tsx): who they are, ask them a
// question, about, what they help with, links, how it works and sharing on the left; the
// call card (lengths, prices, next open times, Book a consultation and Chat) beside it on a desktop,
// after who they are and Ask on a phone, with the actions pinned to the bottom of the screen.
// The same content as before. The open times are shown to set expectations: the time is
// picked in the chat after Book a consultation (the page never sent one).
import { useEffect, useState, type ReactNode } from "react";
import {
  CalendarIcon, CheckIcon, ClockIcon, GlobeIcon, LinkIcon, MapPinIcon, MessageCircleIcon, ShieldCheckIcon,
  Spinner, VideoIcon, cn,
} from "@/components/ui";
import { getExpert } from "@/lib/api/expert";
import { useSession } from "@/lib/chats/session";
import { saveDraft } from "@/lib/public/draft";
import type { PublicExpert } from "@/components/public/types";
import { WiQr } from "@/components/public/WiQr";
import { askLine } from "@/components/public/WiCard";

type Action = "chat" | "book";

const TIMES_SHOWN = 6;
const length = (n: number) => (n % 60 === 0 ? `${n / 60} hr` : `${n} min`);
const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; } };
const zoneCity = (zone: string | null) => (zone ? zone.split("/").pop()!.replaceAll("_", " ") : "");

// id: the expert's id (the API); address: what is in the page's URL - the name, or an old id link.
export function ExpertPage({ id, address, data }: { id: string; address: string; data: PublicExpert }) {
  const session = useSession();
  const { profile } = data;
  const first = profile.first_name || profile.name;
  const [busy, setBusy] = useState<Action | null>(null);
  const [copied, setCopied] = useState(false);
  const [question, setQuestion] = useState("");
  const signedIn = session.status === "ready";

  const offerings = [...profile.offerings].sort((a, b) => a.duration_minutes - b.duration_minutes);
  const [minutes, setMinutes] = useState(offerings[0]?.duration_minutes ?? data.open_minutes);
  const times = (data.open_times_by_length?.[String(minutes)] ?? (minutes === data.open_minutes ? data.open_times : []))
    .slice(0, TIMES_SHOWN);
  const starters = data.starter_questions ?? [];
  const url = data.public_url || (typeof window !== "undefined" ? window.location.origin + window.location.pathname : "");
  const pitch = `Have a question? Ask ${first} on Wi:`;

  // Whose page is this? Until it is known, Ask, Book and a shared ?do= link wait (Codex
  // review, 2026-12-19: a quick click or a ?do=book link could act before the check).
  // The expert on their own page: no Chat / Book a consultation (you can't consult yourself).
  const [checked, setChecked] = useState<{ id: string; own: boolean } | null>(null);
  const mayBeOwn = signedIn && session.isExpert;
  useEffect(() => {
    if (!mayBeOwn) return;
    let live = true;
    void getExpert().then(
      (mine) => live && setChecked({ id, own: mine?.id === id }),
      () => live && setChecked({ id, own: false }),
    );
    return () => { live = false; };
  }, [mayBeOwn, id]);
  const owner: "unknown" | "own" | "other" = session.status === "loading" ? "unknown"
    : !mayBeOwn ? "other"
      : checked?.id === id ? (checked.own ? "own" : "other") : "unknown";
  const own = owner === "own";

  // Chat and Book a consultation go straight into the chat with this expert in the user app
  // (owner, 2026-12-18): signed in, at once; otherwise through sign-up, which returns there.
  // A question typed here goes to the chat through this tab's storage, never the
  // address (lib/public/draft.ts); Book a consultation opens the call lengths.
  const chatHref = (action: Action) => `/expert-chat?expert=${encodeURIComponent(address)}${action === "book" ? "&book=1" : ""}`;
  const start = (action: Action, asked = "") => {
    if (owner !== "other") return;
    setBusy(action);
    if (asked) saveDraft(address, profile.name, asked);
    const target = chatHref(action);
    window.location.assign(signedIn ? target : `/?signup&next=${encodeURIComponent(target)}`);
  };

  // Back from the chat (the browser's page cache): the buttons are ready again.
  useEffect(() => {
    const ready = () => setBusy(null);
    window.addEventListener("pageshow", ready);
    return () => window.removeEventListener("pageshow", ready);
  }, []);

  // The chat link (?do=chat) and the book link (?do=book), shared by the expert: the same as the buttons.
  useEffect(() => {
    if (owner !== "other") return;
    const action = new URLSearchParams(window.location.search).get("do");
    if (action !== "chat" && action !== "book") return;
    window.history.replaceState(null, "", window.location.pathname);
    const later = window.setTimeout(() => start(action), 0);
    return () => window.clearTimeout(later);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the session is known
  }, [owner]);

  // The copy buttons show and copy the askwi.ai address (owner, 2026-12-30).
  const shareLink = data.slug ? `https://askwi.ai/@${data.slug}` : url;
  const shown = shareLink.replace(/^https?:\/\//, "");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(shareLink);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch { /* the address bar still has it */ }
  };

  const copyButton = (
    <button type="button" onClick={() => void copy()} className={primaryButton}>
      {copied ? <><CheckIcon size={16} />Link copied</> : <><LinkIcon size={16} /><span className="truncate">{shown || "Copy link"}</span></>}
    </button>
  );
  const actions = own ? copyButton : (
    <div className="flex gap-2 lg:flex-col">
      <button type="button" disabled={busy !== null || owner === "unknown"} onClick={() => start("book")} className={primaryButton}>
        {busy === "book" ? <Spinner size={16} /> : <><CalendarIcon size={16} />Book a consultation</>}
      </button>
      <button type="button" disabled={busy !== null || owner === "unknown"} onClick={() => start("chat")} className={secondaryButton}>
        {busy === "chat" ? <Spinner size={16} /> : <><MessageCircleIcon size={16} /><span className="lg:hidden">Chat</span><span className="hidden lg:inline">Chat with {first}</span></>}
      </button>
    </div>
  );

  return (
    <main className="mx-auto w-full max-w-[1080px] flex-1 px-4 pb-32 pt-6 sm:px-6 lg:pb-16 lg:pt-10">
      <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_360px] lg:gap-x-8">
        {/* Who they are */}
        <header className="flex flex-col gap-4 rounded-2xl border border-border-subtle bg-surface-card p-5 sm:flex-row sm:items-center sm:gap-5 sm:p-6 lg:col-start-1 lg:row-start-1">
          <Avatar url={profile.avatar.url} initials={profile.avatar.initials} />
          <div className="flex min-w-0 flex-col gap-1.5">
            <h1 className="m-0 text-[26px] font-semibold leading-8 tracking-[-0.01em] text-ink sm:text-[28px] sm:leading-9">{profile.name}</h1>
            {profile.headline && <p className="m-0 text-[15px] leading-[22px] text-text-secondary">{profile.headline}</p>}
            <ul className="m-0 mt-1 flex list-none flex-wrap items-center gap-x-4 gap-y-1.5 p-0 text-[13px] text-text-secondary">
              {profile.verified && (
                <li className="inline-flex items-center gap-1.5 font-medium text-success"><ShieldCheckIcon size={14} />Verified by Wi</li>
              )}
              {profile.city && <li className="inline-flex items-center gap-1.5"><MapPinIcon size={14} />{profile.city}</li>}
              {profile.years_experience ? (
                <li className="inline-flex items-center gap-1.5"><ClockIcon size={14} />{profile.years_experience}+ years of experience</li>
              ) : null}
            </ul>
          </div>
        </header>

        <div className="flex min-w-0 flex-col lg:col-start-1 lg:row-start-2">
          {/* Ask a question: it opens the chat with them */}
          <Card title={`Ask ${first} a question`} note={own ? "This is your public page, as visitors see it. Ask and Book work for them, not for you." : `${first} replies in the chat on Wi.`}>
            <form className="flex items-center gap-2 rounded-xl border border-border-control bg-surface-card p-1.5 pl-3.5 focus-within:border-ink"
                  onSubmit={(e) => { e.preventDefault(); if (question.trim()) start("chat", question.trim()); }}>
              <input value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={1000}
                     aria-label={`Your question for ${first}`} placeholder={`What would you like to ask ${first}?`}
                     className="h-9 min-w-0 flex-1 border-0 bg-transparent text-[15px] text-ink outline-none placeholder:text-text-muted" />
              <button type="submit" disabled={own || owner === "unknown" || !question.trim() || busy !== null}
                      className="inline-flex h-9 shrink-0 items-center rounded-lg bg-brand-blue px-4 text-sm font-medium text-white hover:bg-brand-blue-hover disabled:bg-surface-sunk disabled:text-text-muted">
                {busy === "chat" ? <Spinner size={15} /> : "Ask"}
              </button>
            </form>
            {starters.length > 0 && (
              <ul className="m-0 mt-3 flex list-none flex-wrap gap-2 p-0" aria-label="Questions people ask">
                {starters.map((q) => (
                  <li key={q}>
                    <button type="button" aria-pressed={question === q} onClick={() => setQuestion(q)}
                            className={cn("rounded-pill border px-3 py-1.5 text-left text-[13px] leading-[18px] text-ink",
                                          question === q ? "border-brand-blue bg-tint-selected" : "border-border-subtle bg-surface-subtle hover:bg-surface-card")}>
                      {q}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        {/* The call: beside the profile on a desktop (sticky), after Ask on a phone */}
        <aside className="flex min-w-0 flex-col gap-4 rounded-2xl border border-border-subtle bg-surface-card p-5 shadow-card lg:sticky lg:top-20 lg:col-start-2 lg:row-span-3 lg:row-start-1 lg:self-start">
          <div className="flex items-baseline justify-between gap-3">
            <h2 className="m-0 text-[16px] font-semibold text-ink">Book a video call</h2>
            {offerings[0] && <span className="text-[13px] text-text-muted">from <span className="font-semibold text-ink">{offerings[0].price}</span></span>}
          </div>
          {offerings.length > 0 ? (
            <ul className="m-0 flex list-none flex-col gap-2 p-0" aria-label="Call lengths">
              {offerings.map((o) => {
                const on = o.duration_minutes === minutes;
                return (
                  <li key={o.duration_minutes}>
                    <button type="button" aria-pressed={on} onClick={() => setMinutes(o.duration_minutes)}
                            className={cn("flex h-11 w-full items-center justify-between rounded-lg border px-3.5 text-sm",
                                          on ? "border-brand-blue bg-tint-selected" : "border-border-subtle hover:bg-surface-subtle")}>
                      <span className="inline-flex items-center gap-2 text-ink"><VideoIcon size={15} className="text-text-muted" />{length(o.duration_minutes)}</span>
                      <span className="font-semibold text-ink">{o.price}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="m-0 text-sm text-text-secondary">{first} hasn&apos;t set call prices yet. You can still chat.</p>
          )}
          <div>
            <h3 className="m-0 text-[13px] font-medium text-text-secondary">
              Next open times{data.timezone ? ` · ${zoneCity(data.timezone)} time` : ""}
            </h3>
            {times.length ? (
              <ul className="m-0 mt-1.5 flex list-none flex-col p-0">
                {times.map((t) => {
                  const at = t.label.lastIndexOf(", ");
                  return (
                    <li key={t.starts_at} className="flex items-center justify-between border-t border-border-subtle py-2 text-[13.5px] first:border-t-0">
                      <span className="text-ink">{at < 0 ? t.label : t.label.slice(0, at)}</span>
                      <span className="font-medium tabular-nums text-ink">{at < 0 ? "" : t.label.slice(at + 2)}</span>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="m-0 mt-1.5 text-sm text-text-muted">No open times right now. Ask {first} in the chat and they&apos;ll find one.</p>
            )}
            {times.length > 0 && <p className="m-0 mt-1 text-xs text-text-muted">You pick your time after Book a consultation.</p>}
          </div>
          <div className="hidden lg:block">{own ? <OwnNote /> : null}{actions}</div>
          {!own && !signedIn && session.status !== "loading" && (
            <p className="m-0 hidden text-center text-xs text-text-muted lg:block">You&apos;ll confirm your number on WhatsApp first. Reminders come there too.</p>
          )}
        </aside>

        <div className="flex min-w-0 flex-col gap-5 lg:col-start-1 lg:row-start-3">
          {profile.about && (
            <Card title={`About ${first}`}>
              <p className="m-0 whitespace-pre-line text-[15px] leading-6 text-ink">{profile.about}</p>
            </Card>
          )}

          {profile.expertises.length > 0 && (
            <Card title="Can help with">
              <ul className="m-0 flex list-none flex-wrap gap-2 p-0">
                {profile.expertises.map((e) => (
                  <li key={e.id} className="rounded-pill border border-border-subtle bg-surface-subtle px-3 py-1 text-[13px] font-medium text-ink">{e.name}</li>
                ))}
              </ul>
            </Card>
          )}

          {data.links.length > 0 && (
            <Card title={`Find ${first} online`}>
              <ul className="m-0 flex list-none flex-col gap-1 p-0">
                {data.links.map((l) => (
                  <li key={l.url}>
                    <a href={l.url} target="_blank" rel="noopener noreferrer nofollow"
                       className="-mx-2 flex items-center gap-3 rounded-md px-2 py-2 no-underline hover:bg-surface-subtle">
                      <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-surface-subtle text-text-secondary"><GlobeIcon size={15} /></span>
                      <span className="flex min-w-0 flex-col">
                        <span className="truncate text-sm font-medium text-ink">{l.label && !/^https?:/.test(l.label) ? l.label : host(l.url)}</span>
                        <span className="truncate text-xs text-text-muted">{host(l.url)}</span>
                      </span>
                    </a>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <Card title="How it works">
            <ol className="m-0 grid list-none grid-cols-1 gap-4 p-0 sm:grid-cols-3">
              <Step icon={<MessageCircleIcon size={16} />} title="Ask" detail={`Write your question. ${first} replies in the chat.`} />
              <Step icon={<CalendarIcon size={16} />} title="Book" detail="Pick a call length and one of the open times." />
              <Step icon={<VideoIcon size={16} />} title="Talk" detail="Join the video call at your time. Reminders come on WhatsApp." />
            </ol>
          </Card>

          <Card title={`Know someone who should talk to ${first}?`} note={`Share this page. They can ask ${first} a question or book a consultation.`}>
            {/* Stacked on every screen: beside the buttons, the bigger code left the address no room. */}
            <div className="flex flex-col gap-3">
              {data.public_url && (
                // The code above the address on a phone (beside it, 160 px left the address no room).
                <div className="flex min-w-0 flex-1 flex-col items-center gap-3 rounded-lg border border-border-subtle p-3 text-center sm:flex-row sm:text-left">
                  {/* 160 px, the same as the expert's Profile: it scans from a screen even for the longest address. */}
                  <WiQr expertId={id} size={160} label={`QR code for ${profile.name}'s Wi page`} />
                  <div className="flex min-w-0 max-w-full flex-col gap-0.5">
                    <span className="truncate text-sm font-medium text-ink">{host(url)}{new URL(url, "https://x").pathname}</span>
                    <span className="text-xs leading-4 text-text-muted">{askLine(data.ask_me ?? null)}</span>
                  </div>
                </div>
              )}
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={() => void copy()}
                        className="inline-flex h-8 items-center gap-1.5 rounded-md bg-brand-blue px-3 text-[13px] font-medium text-white hover:bg-brand-blue-hover">
                  {copied ? <><CheckIcon size={14} />Copied</> : <><LinkIcon size={14} />Copy link</>}
                </button>
                {[
                  ["WhatsApp", `https://wa.me/?text=${encodeURIComponent(`${pitch} ${url}`)}`],
                  ["LinkedIn", `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(url)}`],
                  ["X", `https://twitter.com/intent/tweet?text=${encodeURIComponent(pitch)}&url=${encodeURIComponent(url)}`],
                ].map(([label, href]) => (
                  <a key={label} href={href} target="_blank" rel="noopener noreferrer"
                     className="inline-flex h-8 items-center rounded-md border border-border-control px-3 text-[13px] font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink">
                    {label}
                  </a>
                ))}
              </div>
            </div>
          </Card>
        </div>
      </div>

      {/* A phone: the actions stay at the bottom of the screen. */}
      <div className="fixed inset-x-0 bottom-0 z-10 flex flex-col gap-2 border-t border-border-subtle bg-surface-card/95 px-4 pb-4 pt-3 backdrop-blur lg:hidden">
        {own ? <OwnNote /> : null}
        {actions}
        {!own && !signedIn && session.status !== "loading" && (
          <p className="m-0 text-center text-xs text-text-muted">You&apos;ll confirm your number on WhatsApp first.</p>
        )}
      </div>
    </main>
  );
}

const primaryButton =
  "inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-brand-blue px-4 text-[15px] font-semibold text-white hover:bg-brand-blue-hover disabled:opacity-60";
const secondaryButton =
  "inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-border-control bg-surface-card px-4 text-[15px] font-semibold text-ink hover:bg-surface-subtle disabled:opacity-60";

function OwnNote() {
  return <p className="m-0 mb-2 text-[13px] text-text-secondary">This is your public page. Share the link so people can reach you.</p>;
}

function Avatar({ url, initials }: { url: string | null; initials: string }) {
  return url ? (
    // eslint-disable-next-line @next/next/no-img-element -- the expert's photo URL
    <img src={url} alt="" width={88} height={88} referrerPolicy="no-referrer" className="size-[72px] shrink-0 rounded-full object-cover sm:size-[88px]" />
  ) : (
    <span aria-hidden="true" className="flex size-[72px] shrink-0 items-center justify-center rounded-full bg-surface-sunk text-[24px] font-semibold text-text-secondary sm:size-[88px] sm:text-[28px]">
      {initials}
    </span>
  );
}

function Card({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="rounded-2xl border border-border-subtle bg-surface-card p-5">
      <div className="mb-3 flex min-w-0 flex-col gap-0.5">
        <h2 className="m-0 text-[15px] font-semibold leading-[22px] text-ink">{title}</h2>
        {note && <p className="m-0 text-[13px] leading-[18px] text-text-muted">{note}</p>}
      </div>
      {children}
    </section>
  );
}

function Step({ icon, title, detail }: { icon: ReactNode; title: string; detail: string }) {
  return (
    <li className="flex gap-3 sm:flex-col sm:gap-2">
      <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-surface-subtle text-ink">{icon}</span>
      <span className="flex flex-col gap-0.5">
        <span className="text-[14px] font-semibold text-ink">{title}</span>
        <span className="text-[13px] leading-5 text-text-secondary">{detail}</span>
      </span>
    </li>
  );
}
