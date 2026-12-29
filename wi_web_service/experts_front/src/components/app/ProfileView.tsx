"use client";
// The expert's own Profile in the expert app (owner, 2026-12-29: "keep the content intact
// but change the UI to professional"). The same content as their public page - who they
// are, what they help with, their consultations and open times, the questions visitors
// can ask, their links and the share card - laid out as a calm profile: a header with
// the actions, the details on the left, consultations and sharing on the right (one
// column on a phone). Each part they can change has its pencil. The public page itself
// (/@handle, components/public) is unchanged.
import { useState, type ReactNode } from "react";
import { CheckIcon, ClockIcon, ExternalLinkIcon, GlobeIcon, LinkIcon, MapPinIcon, ShieldCheckIcon, cn } from "@/components/ui";
import { type PublicExpert } from "@/components/public/DesktopProfile";
import { EditButton } from "@/components/public/EditButton";
import { PhotoEditButton } from "@/components/public/PhotoEditButton";
import { WiQr } from "@/components/public/WiQr";
import { askLine } from "@/components/public/WiCard";

const length = (n: number) => (n % 60 === 0 ? `${n / 60} hr` : `${n} min`);
const host = (url: string) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; } };
const zoneCity = (zone: string | null) => (zone ? zone.split("/").pop()!.replaceAll("_", " ") : "");
const TIMES_SHOWN = 6;

export function ProfileView({ data }: { data: PublicExpert }) {
  const { profile } = data;
  const first = profile.first_name || profile.name;
  const offerings = [...profile.offerings].sort((a, b) => a.duration_minutes - b.duration_minutes);
  const [minutes, setMinutes] = useState(offerings[0]?.duration_minutes ?? data.open_minutes);
  const times = (data.open_times_by_length?.[String(minutes)] ?? (minutes === data.open_minutes ? data.open_times : []))
    .slice(0, TIMES_SHOWN);
  const url = data.public_url || "";
  const pageHref = data.slug ? `/@${encodeURIComponent(data.slug)}` : url;
  const starters = data.starter_questions ?? [];
  const [copied, setCopied] = useState(false);
  const pitch = `Have a question? Ask ${first} on Wi:`;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url || window.location.origin + pageHref);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch { /* the link is on screen */ }
  };

  return (
    <div className="flex w-full flex-col gap-5">
      {/* Who they are, and what they can do from here */}
      <header className="flex flex-col gap-5 rounded-2xl border border-border-subtle bg-surface-card p-5 sm:p-6 md:flex-row md:items-start">
        {/* The photo's pencil sits on its corner (the public page's "Add photo" circle is too big here). */}
        <div className="relative self-start">
          <Avatar url={profile.avatar.url} initials={profile.avatar.initials} />
          <PhotoEditButton className="absolute -bottom-1 -right-1" />
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <div className="flex items-center gap-2">
            <h1 className="m-0 text-[26px] font-semibold leading-8 tracking-[-0.01em] text-ink">{profile.name}</h1>
            <EditButton href="/profile/edit" label="Edit your name, headline and details" className="size-7" />
          </div>
          {profile.headline && <p className="m-0 text-[15px] leading-[22px] text-text-secondary">{profile.headline}</p>}
          <ul className="m-0 mt-1 flex list-none flex-wrap items-center gap-x-4 gap-y-1.5 p-0 text-[13px] text-text-secondary">
            {profile.verified && (
              <li className="inline-flex items-center gap-1.5 font-medium text-success"><ShieldCheckIcon size={14} />Verified by Wi</li>
            )}
            {profile.city && <li className="inline-flex items-center gap-1.5"><MapPinIcon size={14} />{profile.city}</li>}
            <li className="inline-flex items-center gap-1.5">
              <ClockIcon size={14} />
              {profile.years_experience ? `${profile.years_experience}+ years of experience` : "Add your years of experience"}
            </li>
          </ul>
        </div>
        <div className="flex flex-wrap gap-2 md:flex-col md:items-stretch">
          <button type="button" onClick={() => void copy()}
                  className="inline-flex h-9 items-center justify-center gap-2 rounded-md bg-brand-blue px-4 text-sm font-medium text-white hover:bg-brand-blue-hover">
            {copied ? <><CheckIcon size={15} />Link copied</> : <><LinkIcon size={15} />Copy link</>}
          </button>
          {pageHref && (
            // The public page is outside the app's pages: a plain link, a new tab.
            <a href={pageHref} target="_blank" rel="noopener noreferrer"
               className="inline-flex h-9 items-center justify-center gap-2 rounded-md border border-border-control bg-surface-card px-4 text-sm font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink">
              <ExternalLinkIcon size={15} />View public page
            </a>
          )}
        </div>
      </header>

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="flex min-w-0 flex-col gap-5">
          <Card title={`About ${first}`} edit={<EditButton href="/profile/edit" label={`Edit About ${first}`} className="size-7" />}>
            {profile.about
              ? <p className="m-0 whitespace-pre-line text-[15px] leading-6 text-ink">{profile.about}</p>
              : <p className="m-0 text-[15px] text-text-muted">Tell people what you do and how a call helps.</p>}
          </Card>

          {profile.expertises.length > 0 && (
            <Card title="Can help with">
              <ul className="m-0 flex list-none flex-wrap gap-2 p-0">
                {profile.expertises.map((e) => (
                  <li key={e.id} className="rounded-pill border border-border-subtle bg-surface-subtle px-3 py-1 text-[13px] font-medium text-ink">{e.name}</li>
                ))}
              </ul>
            </Card>
          )}

          {starters.length > 0 && (
            <Card title={`Questions people can ask ${first}`} note="Shown on your public page; a question opens a chat with you.">
              <ul className="m-0 flex list-none flex-col p-0">
                {starters.map((q) => (
                  <li key={q} className="border-t border-border-subtle py-2.5 text-[15px] leading-[22px] text-ink first:border-t-0 first:pt-0">{q}</li>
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
        </div>

        <aside className="flex min-w-0 flex-col gap-5">
          <Card title="Consultations" edit={<EditButton href="/prices" label="Edit prices and call lengths" className="size-7" />}>
            {offerings.length ? (
              <ul className="m-0 flex list-none flex-col gap-2 p-0">
                {offerings.map((o) => {
                  const on = o.duration_minutes === minutes;
                  return (
                    <li key={o.duration_minutes}>
                      <button type="button" aria-pressed={on} onClick={() => setMinutes(o.duration_minutes)}
                              className={cn("flex h-11 w-full items-center justify-between rounded-lg border px-3.5 text-sm",
                                            on ? "border-brand-blue bg-tint-selected" : "border-border-subtle hover:bg-surface-subtle")}>
                        <span className="inline-flex items-center gap-2 text-ink"><ClockIcon size={15} className="text-text-muted" />{length(o.duration_minutes)} video call</span>
                        <span className="font-semibold text-ink">{o.price}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="m-0 text-sm text-text-muted">Set your prices so people can book you.</p>
            )}
            <div className="mt-4 flex items-center justify-between gap-2">
              <h3 className="m-0 text-[13px] font-medium text-text-secondary">
                Next open times{data.timezone ? ` · ${zoneCity(data.timezone)} time` : ""}
              </h3>
              <EditButton href="/calendar/availability" label="Edit your hours" className="size-7" />
            </div>
            {times.length ? (
              <ul className="m-0 mt-2 flex list-none flex-col p-0">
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
              <p className="m-0 mt-2 text-sm text-text-muted">No open times right now. People can still ask you for one in the chat.</p>
            )}
          </Card>

          <Card title="Share your page" note={`People can ask ${first} a question or book a call.`}>
            {url && (
              <div className="flex items-center gap-3 rounded-lg border border-border-subtle p-3">
                <WiQr value={url} size={72} label={`QR code for ${profile.name}'s Wi page`} />
                <div className="flex min-w-0 flex-col gap-0.5">
                  <span className="truncate text-sm font-medium text-ink">{host(url)}{new URL(url, "https://x").pathname}</span>
                  <span className="text-xs leading-4 text-text-muted">{askLine(data.ask_me ?? null)}</span>
                </div>
              </div>
            )}
            <div className="mt-3 flex flex-wrap gap-2">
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
          </Card>
        </aside>
      </div>
    </div>
  );
}

function Avatar({ url, initials }: { url: string | null; initials: string }) {
  return url ? (
    // eslint-disable-next-line @next/next/no-img-element -- the expert's photo URL
    <img src={url} alt="" width={88} height={88} referrerPolicy="no-referrer" className="size-[88px] shrink-0 rounded-full object-cover" />
  ) : (
    <span aria-hidden="true" className="flex size-[88px] shrink-0 items-center justify-center rounded-full bg-surface-sunk text-[28px] font-semibold text-text-secondary">
      {initials}
    </span>
  );
}

function Card({ title, note, edit, children }: { title: string; note?: string; edit?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-2xl border border-border-subtle bg-surface-card p-5">
      <div className="mb-3 flex items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 className="m-0 text-[15px] font-semibold leading-[22px] text-ink">{title}</h2>
          {note && <p className="m-0 text-[13px] leading-[18px] text-text-muted">{note}</p>}
        </div>
        {edit}
      </div>
      {children}
    </section>
  );
}
