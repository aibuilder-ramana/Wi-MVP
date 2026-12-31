"use client";
// The expert's dashboard, the Profile tab (owner, 2026-12-17; the "Wi Expert
// Onboarding" canvas's Dashboard, in the user app's look). A phone: one column.
// A wide screen: two - who you are and your expertise on the left, your
// availability and public page on the right. "Finish your setup" and
// "Notifications" live in Settings (owner, 2026-12-19): SetupPanel and
// NotificationsPanel below, rendered by the Settings page.
//
//   Welcome to Wi! (right after sign-up, until dismissed)
//   profile card       | Your availability
//   Your expertise     | Your public page
import { loadAvailability, useCalendar } from "@/lib/calendar/store";
import { AvailabilityCard } from "@/components/availability/AvailabilityCard";
import { CalendarAlerts } from "@/components/availability/CalendarAlerts";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { AwardIcon, BotIcon, CalendarIcon, CheckIcon, ChevronRightIcon, CloseIcon, GlobeIcon, LinkIcon, Logo,
         MessageCircleIcon, Switch, WalletIcon, cn } from "@/components/ui";
import { setGlobalTwin } from "@/lib/api/chats";
import { setSessionTwin, useSession } from "@/lib/chats/session";
import type { ExpertOut } from "@/lib/api/types";
import type { MeTwin } from "@/lib/chats/types";
import { formatDuration, formatMoney } from "@/lib/onboarding/pricing";

const WELCOME_KEY = "wi.expert.welcomed";

// Terms and privacy live in Settings (owner, 2026-12-18), not under the dashboard.
export function ExpertDashboard({ expert, verified }: {
  expert: ExpertOut; twin: MeTwin | null; verified: boolean;
}) {
  const first = expert.identity?.first_name ?? "";
  const name = [expert.identity?.first_name, expert.identity?.last_name].filter(Boolean).join(" ") || "Your profile";
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("") || "?";
  const areas = expert.expertises.filter((e) => e.status === "confirmed");


  return (
    <div className="flex flex-col gap-5 lg:gap-6">
      {expert.features.calendar && <CalendarAlerts />}
      <Welcome first={first} silverAt={expert.silver_at} />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:gap-6">
        <div className="flex flex-col gap-5 lg:gap-6">
          <Panel>
            <div className="relative flex items-center gap-4 pr-24">
              <Link href="/profile/edit"
                    className="absolute right-0 top-0 inline-flex h-9 items-center rounded-lg border border-border-control bg-surface-card px-3.5 text-[13.5px] font-medium text-ink no-underline hover:bg-surface-subtle">
                Edit profile
              </Link>
              {expert.identity?.avatar_url ? (
                // eslint-disable-next-line @next/next/no-img-element -- a Google photo URL
                <img src={expert.identity.avatar_url} alt="" width={64} height={64} referrerPolicy="no-referrer"
                     className="size-16 shrink-0 rounded-full object-cover ring-4 ring-surface-subtle" />
              ) : (
                <span className="flex size-16 shrink-0 items-center justify-center rounded-full bg-ink text-[22px] font-semibold text-surface-card ring-4 ring-surface-subtle">{initials}</span>
              )}
              <div className="flex min-w-0 flex-col gap-1">
                <h1 className="m-0 truncate text-[22px] font-semibold leading-7 tracking-[-0.02em] text-ink">{name}</h1>
                {expert.profile?.headline && <p className="m-0 line-clamp-2 text-[14px] text-text-secondary">{expert.profile.headline}</p>}
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {verified && <Pill tone="success"><CheckIcon size={12} />Verified by Wi</Pill>}
                  <Pill tone={expert.bookable ? "success" : "muted"}>{expert.bookable ? "Bookable" : "Not bookable yet"}</Pill>
                  {expert.profile?.city && <Pill tone="muted">{expert.profile.city}</Pill>}
                </div>
              </div>
            </div>
            {expert.profile?.about && (
              <p className="m-0 line-clamp-3 border-t border-border-subtle pt-4 text-[14px] leading-6 text-text-secondary">{expert.profile.about}</p>
            )}
          </Panel>

          <Panel title="Your expertise"
                 aside={<Link href="/profile/edit" className="text-[13px] font-medium text-text-secondary no-underline hover:text-ink">Manage</Link>}>
            {areas.length ? (
              <div className="flex flex-wrap gap-2">
                {areas.map((a) => (
                  <span key={a.expertise} className="inline-flex items-center gap-1.5 rounded-pill border border-border-subtle bg-surface-card px-3 py-1.5 text-[13.5px] font-medium text-ink">
                    <AwardIcon size={14} className="text-text-muted" />{a.title}
                  </span>
                ))}
              </div>
            ) : (
              <p className="m-0 text-[14px] text-text-muted">No areas yet.</p>
            )}
          </Panel>

        </div>

        <div className="flex flex-col gap-5 lg:gap-6">
          {expert.features.calendar && <AvailabilityCard />}

          {expert.lifecycle !== "onboarding" && expert.public_slug && <PublicPage handle={expert.public_slug} first={first} />}

        </div>
      </div>
    </div>
  );
}

type Step = { icon: ReactNode; title: string; detail: string; href: string; done: boolean };

/** "Your public page": the link anyone can open (/@<handle>), the chat
 *  link that opens the question box (?do=chat), and one-tap
 *  sharing. A shared link shows the expert's card in WhatsApp, LinkedIn and X (expert_share.py). */
function PublicPage({ handle }: { handle: string; first?: string }) {
  const [copied, setCopied] = useState<"page" | "chat" | null>(null);
  const [origin, setOrigin] = useState("");
  const [canShare, setCanShare] = useState(false);
  useEffect(() => {
    const later = window.setTimeout(() => {
      // On Wi's own domains the shared address is always askwi.ai (owner, 2026-12-30);
      // a dev address stays as it is.
      const ours = ["beta.getwi.app", "askwi.ai"].includes(window.location.hostname);
      setOrigin(ours ? "https://askwi.ai" : window.location.origin);
      setCanShare(typeof navigator.share === "function");
    }, 0);
    return () => window.clearTimeout(later);
  }, []);
  const page = `${origin}/@${handle}`;
  const chat = `${page}?do=chat`;
  const pitch = "Have a question? Chat with me or book a consultation on Wi:";
  const copy = async (what: "page" | "chat") => {
    try {
      await navigator.clipboard.writeText(what === "page" ? page : chat);
      setCopied(what);
      window.setTimeout(() => setCopied(null), 1800);
    } catch { /* the link is on screen to copy by hand */ }
  };
  const shareNative = () => void navigator.share({ title: "My Wi profile", text: pitch, url: page }).catch(() => {});
  const targets = [
    { label: "WhatsApp", href: `https://wa.me/?text=${encodeURIComponent(`${pitch} ${page}`)}` },
    { label: "LinkedIn", href: `https://www.linkedin.com/sharing/share-offsite/?url=${encodeURIComponent(page)}` },
    { label: "X", href: `https://twitter.com/intent/tweet?text=${encodeURIComponent(pitch)}&url=${encodeURIComponent(page)}` },
  ];
  return (
    <Panel title="Your public page">
      <p className="m-0 text-[13px] leading-5 text-text-secondary">
        Share it anywhere. People see your profile, prices and open times, and can chat with you or book a consultation.
      </p>
      <div className="flex items-center gap-2 rounded-lg border border-border-subtle bg-surface-subtle px-3 py-2">
        <GlobeIcon size={15} className="shrink-0 text-text-muted" />
        <span className="min-w-0 flex-1 truncate text-[13px] text-ink">{page.replace(/^https?:\/\//, "")}</span>
      </div>
      <div className="flex gap-2">
        <button type="button" onClick={() => void copy("page")}
                className="inline-flex h-9 flex-1 items-center justify-center gap-1.5 rounded-lg bg-brand-blue px-3 text-[13.5px] font-semibold text-white hover:opacity-90">
          {copied === "page" ? <><CheckIcon size={15} />Copied</> : <><LinkIcon size={15} /><span className="truncate">{page.replace(/^https?:\/\//, "")}</span></>}
        </button>
        <a href={page} target="_blank" rel="noreferrer"
           className="inline-flex h-9 flex-1 items-center justify-center rounded-lg border border-border-control bg-surface-card px-3 text-[13.5px] font-semibold text-ink no-underline hover:bg-surface-subtle hover:text-ink">
          View page
        </a>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="mr-1 text-[12.5px] text-text-muted">Share on</span>
        {targets.map((s) => (
          <a key={s.label} href={s.href} target="_blank" rel="noopener noreferrer"
             className="rounded-pill border border-border-subtle bg-surface-card px-3 py-1 text-[12.5px] font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink">
            {s.label}
          </a>
        ))}
        {canShare && (
          <button type="button" onClick={shareNative}
                  className="rounded-pill border border-border-subtle bg-surface-card px-3 py-1 text-[12.5px] font-medium text-ink hover:bg-surface-subtle">
            More…
          </button>
        )}
      </div>
      <button type="button" onClick={() => void copy("chat")}
              className="flex items-center gap-2 self-start text-[12.5px] font-medium text-text-secondary hover:text-ink">
        <MessageCircleIcon size={14} />
        {copied === "chat" ? "Chat link copied" : "Copy a link that opens a chat with you"}
      </button>
    </Panel>
  );
}

/** "Welcome to Wi!" right after sign-up (within a day), until dismissed on this device. */
function Welcome({ first, silverAt }: { first: string; silverAt: string | null }) {
  const [show, setShow] = useState(false);
  useEffect(() => {
    const fresh = silverAt ? Date.now() - new Date(silverAt).getTime() < 24 * 3600 * 1000 : false;
    let seen = false;
    try { seen = window.localStorage.getItem(WELCOME_KEY) === "1"; } catch { /* private window */ }
    const timer = window.setTimeout(() => setShow(fresh && !seen), 0);
    return () => window.clearTimeout(timer);
  }, [silverAt]);
  if (!show) return null;
  const close = () => {
    setShow(false);
    try { window.localStorage.setItem(WELCOME_KEY, "1"); } catch { /* private window */ }
  };
  return (
    <section className="relative flex items-start gap-4 rounded-2xl border border-border-subtle bg-surface-card p-5 shadow-card">
      <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-surface-subtle"><Logo size={24} /></span>
      <div className="flex flex-1 flex-col gap-1 pr-6">
        <h2 className="m-0 text-[17px] font-semibold text-ink">Welcome to Wi{first ? `, ${first}` : ""}!</h2>
        <p className="m-0 text-[14px] leading-5 text-text-secondary">
          You&apos;re all set. Your expert account is ready. Finish the steps below so people can book you.
        </p>
      </div>
      <button type="button" aria-label="Dismiss" onClick={close}
              className="absolute right-3 top-3 flex size-8 items-center justify-center rounded-lg text-text-muted hover:bg-surface-subtle hover:text-ink">
        <CloseIcon size={16} />
      </button>
    </section>
  );
}

function Panel({ title, aside, children }: { title?: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3.5 rounded-2xl border border-border-subtle bg-surface-card p-5">
      {title && (
        <div className="flex items-center justify-between gap-3">
          <h2 className="m-0 text-[15px] font-semibold text-ink">{title}</h2>
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

function Pill({ tone, children }: { tone: "success" | "muted"; children: ReactNode }) {
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-pill px-2 py-0.5 text-[12px] font-medium",
                        tone === "success" ? "bg-success-tint text-success-ink" : "bg-surface-subtle text-text-secondary")}>
      {children}
    </span>
  );
}


/** "Finish your setup" (shown in Settings): prices, availability, the twin switch, and twin training as coming soon. */
export function SetupPanel({ expert }: { expert: ExpertOut }) {
  const prices = expert.offerings.map((o) => `${formatDuration(o.duration_minutes)} · ${formatMoney(o.price_minor / 100, o.currency)}`);
  // Saved hours (either availability screen writes the same row) tick the step.
  const calendar = useCalendar();
  useEffect(() => {
    if (expert.features.calendar) void loadAvailability();
  }, [expert.features.calendar]);
  const hasHours = Boolean(calendar.availability?.availability);
  const steps: Step[] = [
    { icon: <WalletIcon />, title: "Set your consultation prices", href: "/prices",
      done: expert.offerings.length > 0,
      detail: expert.offerings.length ? prices.join("  ·  ") : "People can book you once your prices are set" },
    ...(expert.features.calendar ? [{ icon: <CalendarIcon />, title: "Set your availability", href: "/calendar/availability",
      done: hasHours, detail: hasHours ? "Done. People can book your open times" : "When people can book a consultation with you" }] : []),
  ];
  const left = steps.filter((s) => !s.done).length;
  return (
    <Panel title={left ? "Finish your setup" : "All set"}
           aside={<span className="text-[12.5px] font-medium text-text-muted">{steps.length - left} of {steps.length}</span>}>
      <div className="h-1.5 overflow-hidden rounded-pill bg-surface-sunk">
        <div className="h-1.5 rounded-pill bg-brand-blue transition-[width] duration-500" style={{ width: `${((steps.length - left) / steps.length) * 100}%` }} />
      </div>
      <ul className="m-0 flex list-none flex-col p-0">
        {steps.map((s, i) => (
          <li key={s.title} className={cn(i > 0 && "border-t border-border-subtle")}>
            <Link href={s.href} className="flex items-center gap-3 py-3 no-underline">
              <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-xl [&_svg]:size-[17px]",
                                  s.done ? "bg-success text-white" : "bg-surface-subtle text-ink")}>
                {s.done ? <CheckIcon /> : s.icon}
              </span>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className={cn("text-[14.5px] font-medium", s.done ? "text-text-secondary" : "text-ink")}>{s.title}</span>
                <span className="truncate text-[12.5px] text-text-muted">{s.detail}</span>
              </span>
              <ChevronRightIcon size={16} className="text-text-muted" />
            </Link>
          </li>
        ))}
      </ul>
      <TwinRow />
      {/* "Set up your chat" was unclear (owner, 2026-12-18): it is the twin, shown as coming soon.
          Training it stays coming soon (owner, 2026-12-31); only the on/off switch above is live. */}
      <div className="flex items-center gap-3 border-t border-border-subtle pt-3" aria-disabled="true">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-subtle text-text-muted [&_svg]:size-[17px]"><BotIcon /></span>
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="text-[14.5px] font-medium text-text-secondary">Your twin</span>
          <span className="text-[12.5px] text-text-muted">Answers people in your words while you&apos;re away</span>
        </span>
        <span className="shrink-0 rounded-pill bg-surface-subtle px-2 py-0.5 text-[11.5px] font-medium text-text-secondary">Coming soon</span>
      </div>
    </Panel>
  );
}

/** "Notifications" (shown in Settings): WhatsApp, the one channel today. */
export function NotificationsPanel() {
  return (
    <Panel title="Notifications">
      <div className="flex items-center gap-3">
        <span className="flex size-9 items-center justify-center rounded-xl bg-surface-subtle text-ink [&_svg]:size-[17px]"><MessageCircleIcon /></span>
        <span className="flex flex-1 flex-col">
          <span className="text-[14.5px] font-medium text-ink">WhatsApp</span>
          <span className="text-[12.5px] text-text-muted">New chats and bookings arrive here</span>
        </span>
        <Pill tone="success">On</Pill>
      </div>
    </Panel>
  );
}


/** The twin in all chats, on or off (owner, 2026-12-31: the expert decides; on by default).
 *  On: it answers people in the expert's 1-1 chats. Off: the expert replies to every chat themselves. */
function TwinRow() {
  const session = useSession();
  const on = session.status === "ready" ? (session.me.twin?.enabled ?? true) : true;
  const [pending, setPending] = useState<boolean | null>(null);
  const [error, setError] = useState("");
  const change = async (next: boolean) => {
    setPending(next);
    setError("");
    try {
      setSessionTwin((await setGlobalTwin(next)).twin);
    } catch {
      setError("Couldn't change it. Please try again.");
    } finally {
      setPending(null);
    }
  };
  const shown = pending ?? on;
  return (
    <div className="flex items-center gap-3 border-t border-border-subtle pt-3">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-subtle text-ink [&_svg]:size-[17px]"><MessageCircleIcon /></span>
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="text-[14.5px] font-medium text-ink">Twin replies in your chats</span>
        <span className="text-[12.5px] text-text-muted">
          {error || (shown ? "On: it answers people in your chats, in your words" : "Off: you reply to every chat yourself")}
        </span>
      </span>
      <Switch checked={shown} onChange={(next) => void change(next)} label="Your twin answers in all my chats" hideLabel
              disabled={session.status !== "ready" || pending !== null} />
    </div>
  );
}
