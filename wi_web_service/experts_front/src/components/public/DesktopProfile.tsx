"use client";
// The public expert page from 1024px up (Claude Design, owner 2026-12-19). Below
// 1024px the page is the one it was (app/p/page.tsx). Everything comes from the
// expert's record and the booking data; Ask and Book start the existing chat.
import { useState, type ReactNode } from "react";
import { CheckIcon, Logo, Spinner } from "@/components/ui";
import { EditButton } from "./EditButton";
import { PhotoEditButton } from "./PhotoEditButton";
import { Photo, WI, WiCardSmall } from "./WiCard";

export type Offering = { duration_minutes: number; price: string; price_minor: number; currency: string };
export type OpenTime = { starts_at: string; label: string };
export type PublicExpert = {
  id: string; slug: string | null;
  profile: {
    first_name: string; name: string; headline: string | null; city: string | null; years_experience: number | null;
    about: string | null; avatar: { url: string | null; initials: string }; verified: boolean;
    expertises: { id: string; name: string }[]; offerings: Offering[];
  };
  links: { url: string; label: string; title: string }[];
  open_times: OpenTime[]; open_minutes: number; timezone: string | null;
  open_times_by_length?: Record<string, OpenTime[]>;
  public_url?: string | null; ask_me?: string | null; starter_questions?: string[];
};

const display = "font-display font-bold leading-[1.15] tracking-[-0.025em]";
const length = (n: number) => (n === 60 ? "an hour" : n % 60 === 0 ? `${n / 60} hours` : `${n} minutes`);
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; } };
const city = (zone: string | null) => (zone ? zone.split("/").pop()!.replaceAll("_", " ") : "");

/** "Mon 21 Dec, 8:00 AM" -> ["Mon 21 Dec", "8:00 AM"]. */
function split(label: string): [string, string] {
  const at = label.lastIndexOf(", ");
  return at < 0 ? [label, ""] : [label.slice(0, at), label.slice(at + 2)];
}

/** One link, the first that exists: LinkedIn, then a website (shown as its address), then any other. */
function findOn(links: PublicExpert["links"]): { url: string; text: string } | null {
  const linkedin = links.find((l) => /linkedin\.com\//i.test(l.url));
  if (linkedin) return { url: linkedin.url, text: "LinkedIn" };
  const first = links[0];
  return first ? { url: first.url, text: first.label && !/^https?:/.test(first.label) ? first.label : host(first.url) } : null;
}

export function DesktopProfile({ data, own, busy, signedIn, onAsk, onBook, copied, onCopy, embedded = false }: {
  embedded?: boolean; data: PublicExpert; own: boolean; busy: "chat" | "book" | null; signedIn: boolean;
  onAsk: (question: string) => void; onBook: (lengthMinutes: number) => void; copied: boolean; onCopy: () => void;
}) {
  const { profile } = data;
  const first = profile.first_name || profile.name;
  const offerings = [...profile.offerings].sort((a, b) => a.duration_minutes - b.duration_minutes);
  const [minutes, setMinutes] = useState(offerings[0]?.duration_minutes ?? data.open_minutes);
  const offering = offerings.find((o) => o.duration_minutes === minutes);
  const times = data.open_times_by_length?.[String(minutes)] ?? (minutes === data.open_minutes ? data.open_times : []);
  const [picked, setPicked] = useState(0);
  const chosen = times[Math.min(picked, Math.max(times.length - 1, 0))];
  const starters = data.starter_questions ?? [];
  const [question, setQuestion] = useState("");
  const link = findOn(data.links);
  const url = data.public_url || (typeof window !== "undefined" ? window.location.origin + window.location.pathname : "");
  const nameLines = profile.name.split(" ");
  const pitch = `Have a question? Ask ${first} on Wi:`;

  return (
    <div className={`@container w-full font-sans ${embedded ? "" : "min-h-dvh"}`} style={{ background: WI.page, color: WI.ink }}>
      <div className="mx-auto w-full" style={{ maxWidth: 1120, padding: embedded ? 0 : "0 32px" }}>
        {!embedded && <header className="flex items-center justify-between py-6">
          <a href="/" aria-label="Wi" className="no-underline"><Logo size={38} /></a>
          <nav className="flex items-center gap-7 text-[15px] font-medium">
            <a href="/" className="no-underline" style={{ color: WI.secondary }}>Ask Wi anything</a>
            <a href="#share" className="no-underline" style={{ color: WI.blue }}>Share</a>
          </nav>
        </header>}

        {/* Top: who, ask | photo, call, times */}
        <section className={`grid items-start gap-12 pb-16 @[920px]:grid-cols-[minmax(0,640px)_348px] @[920px]:justify-between @[920px]:gap-x-20 ${embedded ? "pt-2" : "pt-6"}`}>
          <div className="flex min-w-0 flex-col">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[15px]">
              {profile.verified && (
                <span className="inline-flex items-center gap-1.5 font-medium" style={{ color: WI.verifiedText }}>
                  <CheckIcon size={16} style={{ color: WI.verifiedTick }} />Verified by Wi
                </span>
              )}
            </div>
            <h1 className={`${display} m-0 mt-4 [overflow-wrap:anywhere]`}
                style={{ fontSize: "min(8.4cqw, 94px)", lineHeight: 0.95 }}>
              {nameLines.length > 1 ? <>{nameLines[0]}<br />{nameLines.slice(1).join(" ")}</> : profile.name}
            </h1>
            {profile.headline && <p className="m-0 mt-5" style={{ fontSize: 21, color: WI.secondary, lineHeight: 1.4 }}>{profile.headline}</p>}

            {(
              <>
                <h2 className={`${display} m-0 mt-10`} style={{ fontSize: 24 }}>Ask {first} a question</h2>
                <form className="mt-4 flex items-center gap-2" style={{ background: WI.white, borderRadius: 22, border: `1px solid ${WI.control}`, padding: 8, paddingLeft: 20 }}
                      onSubmit={(e) => { e.preventDefault(); if (question.trim()) onAsk(question.trim()); }}>
                  <input value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={1000}
                         aria-label={`Your question for ${first}`} placeholder={`What would you like to ask ${first}?`}
                         className="h-11 min-w-0 flex-1 border-0 bg-transparent text-[17px] outline-none" style={{ color: WI.ink }} />
                  <button type="submit" disabled={own || !question.trim() || busy !== null}
                          className="h-11 shrink-0 rounded-[16px] px-6 text-[16px] font-semibold disabled:opacity-50"
                          style={{ background: WI.blue, color: WI.white }}>
                    {busy === "chat" ? <Spinner size={16} /> : "Ask"}
                  </button>
                </form>
                {own && !embedded && (
                  <p className="m-0 mt-3 text-[14px]" style={{ color: WI.fine }}>This is your public page, as visitors see it. Ask and Book work for them, not for you.</p>
                )}
                {starters.length > 0 && (
                  <ul className="m-0 mt-5 list-none p-0">
                    {starters.map((q) => {
                      const on = question === q;
                      return (
                        <li key={q} style={{ borderTop: `1px solid ${WI.hairline}` }}>
                          <button type="button" onClick={() => setQuestion(q)}
                                  className="flex w-full items-center justify-between gap-3 border-0 bg-transparent py-3 text-left"
                                  style={{ minHeight: 54, fontSize: 17, color: on ? WI.blue : WI.ink }}>
                            <span>{q}</span>{on && <CheckIcon size={18} />}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </>
            )}
          </div>

          <div className="flex flex-col">
            {/* Centred over the Consult card, the same column (owner, 2026-12-19). */}
            <div className="relative mx-auto">
              <Photo url={profile.avatar.url} initials={profile.avatar.initials} size={212} fontSize={64} />
              {embedded && <PhotoEditButton empty={!profile.avatar.url} className="absolute bottom-3 right-3" />}
            </div>
            <div style={{ marginTop: 12, background: WI.blue, borderRadius: 48, padding: 10 }}>
              <div style={{ padding: "18px 18px 14px" }}>
                <div className="flex items-center justify-between gap-3">
                  <div className={display} style={{ fontSize: 32, color: WI.white, lineHeight: 1.1 }}>
                    Consult
                  </div>
                  {embedded && <EditButton href="/prices" label="Edit prices and call lengths" tone="onBlue" />}
                </div>
                {offering && <div style={{ fontSize: 16, color: WI.onBlue, marginTop: 4 }}>{cap(length(offering.duration_minutes))}, {offering.price}, on video</div>}
                {offerings.length > 1 && (
                  <div role="group" aria-label="Call length" className="mt-3 flex flex-wrap gap-1.5">
                    {offerings.map((o) => (
                      <button key={o.duration_minutes} type="button" aria-pressed={o.duration_minutes === minutes}
                              onClick={() => { setMinutes(o.duration_minutes); setPicked(0); }}
                              className="rounded-full px-3 py-1 text-[13px] font-semibold"
                              style={o.duration_minutes === minutes
                                ? { background: WI.white, color: WI.blue, border: `1px solid ${WI.white}` }
                                : { background: "transparent", color: WI.onBlue, border: `1px solid ${WI.onBlue}` }}>
                        {o.duration_minutes % 60 === 0 ? `${o.duration_minutes / 60} hr` : `${o.duration_minutes} min`} · {o.price}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <div style={{ background: WI.white, borderRadius: 38, padding: 18 }}>
                {times.length > 0 ? (
                  <>
                    <div className="mb-3 flex items-center justify-between gap-2">
                      <div className="mb-3 text-[14px] font-medium" style={{ color: WI.secondary }}>
                      Next open times{data.timezone ? `, ${city(data.timezone)} time` : ""}
                    </div>
                      {embedded && <EditButton href="/calendar/availability" label="Edit your hours" />}
                    </div>
                    <div className="flex flex-col gap-2">
                      {times.map((t, i) => {
                        const [day, time] = split(t.label);
                        const on = t === chosen;
                        return (
                          <button key={t.starts_at} type="button" aria-pressed={on} onClick={() => setPicked(i)}
                                  className="flex items-center justify-between px-4 text-[15px] font-medium"
                                  style={{ height: 50, borderRadius: 16, color: WI.ink, background: on ? WI.selected : WI.white,
                                           border: `1px solid ${on ? WI.blue : WI.control}` }}>
                            <span>{day}</span><span>{time}</span>
                          </button>
                        );
                      })}
                    </div>
                    <button type="button" disabled={own || busy !== null} onClick={() => onBook(minutes)}
                            className="mt-3 flex w-full items-center justify-center text-[16px] font-semibold"
                            style={{ height: 54, borderRadius: 18, background: WI.blue, color: WI.white }}>
                      {busy === "book" ? <Spinner size={16} /> : `Book ${chosen.label}`}
                    </button>
                  </>
                ) : (
                  <>
                    <p className="m-0 text-[15px]" style={{ color: WI.secondary }}>
                      No open times right now. Ask {first} in the chat and they&apos;ll find a time.
                    </p>
                    <button type="button" disabled={own || busy !== null} onClick={() => onBook(minutes)}
                            className="mt-3 flex w-full items-center justify-center text-[16px] font-semibold"
                            style={{ height: 54, borderRadius: 18, background: WI.blue, color: WI.white }}>
                      {busy === "book" ? <Spinner size={16} /> : "Request a time"}
                    </button>
                  </>
                )}
                {!own && !signedIn && (
                  <p className="m-0 mt-3 text-[13px] leading-[1.45]" style={{ color: WI.fine }}>
                    You&apos;ll confirm your number on WhatsApp first. Reminders come there too.
                  </p>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* About */}
        {(embedded || profile.about || profile.years_experience || profile.expertises.length > 0 || link) && (
          <section className="grid items-start gap-10 py-14 @[920px]:grid-cols-[minmax(0,640px)_348px] @[920px]:justify-between @[920px]:gap-x-20" style={{ borderTop: `1px solid ${WI.hairline}` }}>
            <div>
              <div className="flex items-center gap-3">
                <h2 className={`${display} m-0`} style={{ fontSize: 30 }}>About {first}</h2>
                {embedded && <EditButton href="/profile/edit" label={`Edit About ${first}`} />}
              </div>
              {profile.about && <p className="m-0 mt-5 whitespace-pre-line" style={{ fontSize: 19, lineHeight: 1.62, color: WI.ink }}>{profile.about}</p>}
            </div>
            <dl className="m-0 flex flex-col gap-6">
              {profile.years_experience || embedded ? (
                <Fact label="Experience" edit={embedded ? <EditButton href="/profile/edit" label="Edit experience" className="size-7" /> : null}>
                  {profile.years_experience ? `${profile.years_experience}+ years` : "Add your years of experience"}
                </Fact>
              ) : null}
              {profile.expertises.length > 0 && <Fact label="Can help as">{profile.expertises.map((e) => e.name).join(", ")}</Fact>}
              {link && (
                <Fact label={`Find ${first} on`}>
                  <a href={link.url} target="_blank" rel="noopener noreferrer nofollow" className="no-underline" style={{ color: WI.blue }}>{link.text}</a>
                </Fact>
              )}
            </dl>
          </section>
        )}

        {/* Share */}
        <section id="share" className="grid items-center gap-10 py-14 @[920px]:grid-cols-[minmax(0,1fr)_464px] @[920px]:gap-x-20" style={{ borderTop: `1px solid ${WI.hairline}` }}>
          <div>
            <h2 className={`${display} m-0`} style={{ fontSize: 30 }}>Know someone who should talk to {first}?</h2>
            <p className="m-0 mt-3" style={{ fontSize: 17, color: WI.secondary, lineHeight: 1.5 }}>
              Share this page. They can ask {first} a question or book a call.
            </p>
            <div className="mt-6 flex flex-wrap items-center gap-2">
              <button type="button" onClick={onCopy} className="h-11 rounded-[14px] px-5 text-[15px] font-semibold"
                      style={{ background: WI.blue, color: WI.white }}>{copied ? "Link copied" : "Copy link"}</button>
              {[
                ["WhatsApp", `https://wa.me/?text=${encodeURIComponent(`${pitch} ${url}`)}`],
                ["LinkedIn", `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(url)}`],
                ["X", `https://twitter.com/intent/tweet?text=${encodeURIComponent(pitch)}&url=${encodeURIComponent(url)}`],
              ].map(([label, href]) => (
                <a key={label} href={href} target="_blank" rel="noopener noreferrer"
                   className="inline-flex h-11 items-center rounded-[14px] px-5 text-[15px] font-semibold no-underline"
                   style={{ color: WI.ink, background: WI.white, border: `1px solid ${WI.control}` }}>{label}</a>
              ))}
            </div>
          </div>
          {url && (
            <WiCardSmall name={profile.name} initials={profile.avatar.initials} photo={profile.avatar.url}
                         askMe={data.ask_me ?? null} url={url} />
          )}
        </section>
      </div>
    </div>
  );
}

function Fact({ label, children, edit }: { label: string; children: ReactNode; edit?: ReactNode }) {
  return (
    <div>
      <dt className="flex items-center gap-2 text-[13px] font-medium uppercase tracking-[0.04em]" style={{ color: WI.fine }}>{label}{edit}</dt>
      <dd className="m-0 mt-1.5 text-[17px] leading-[1.45]" style={{ color: WI.ink }}>{children}</dd>
    </div>
  );
}
