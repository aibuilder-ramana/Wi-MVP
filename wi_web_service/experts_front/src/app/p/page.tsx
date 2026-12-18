"use client";
// An expert's public page (owner, 2026-12-17): /experts/p/<name, e.g. gourav-singal> (or an old
// /experts/p/<expert id> link), open to
// anyone with the link, no sign-in to read it. The server serves this one page
// for every id (wi_web_service/expert_front.py); the id comes from the address.
//
//   Desktop: the profile on the left (who, about, expertise, links, how it
//   works); a sticky card on the right with the prices, the next open times,
//   Book a call and Chat.  Phone: one column, Book a call pinned at the bottom.
//
// Chat / Book a call: signed in, the chat opens here and continues in the user
// app; a visitor signs up first (WhatsApp, in the user app) and comes back here.
// The expert on their own page sees it as others do, with "Copy link" instead.
import { useEffect, useState, type ReactNode } from "react";
import {
  AwardIcon, CalendarIcon, CheckIcon, ClockIcon, LinkIcon, Logo, MessageCircleIcon, ShieldCheckIcon, Spinner,
  VideoIcon, cn,
} from "@/components/ui";
import { ApiError, apiFetch, apiJson } from "@/lib/api/client";
import { getExpert } from "@/lib/api/expert";
import { useSession } from "@/lib/chats/session";

type Offering = { duration_minutes: number; price: string; price_minor: number; currency: string };
type Profile = {
  first_name: string; name: string; headline: string | null; city: string | null; years_experience: number | null;
  about: string | null; avatar: { url: string | null; initials: string }; verified: boolean;
  expertises: { id: string; name: string }[]; offerings: Offering[];
};
type PublicExpert = {
  id: string; slug: string | null; profile: Profile; links: { url: string; label: string; title: string }[];
  open_times: { starts_at: string; label: string }[]; open_minutes: number; timezone: string | null;
};

const BOOK_TEXT = "Hi, I'd like to book a call.";
/** The question a visitor typed before signing up, sent once they are back (same site: same storage). */
const draftKey = (id: string) => `wi.ask.${id}`;

/** The id in /experts/p/<id> (or ?id=, for a local preview). */
function idFromAddress(): string {
  const match = window.location.pathname.match(/\/p\/([^/?#]+)/);
  return decodeURIComponent(match?.[1] ?? new URLSearchParams(window.location.search).get("id") ?? "");
}

export default function PublicExpertPage() {
  const [id, setId] = useState("");
  const [data, setData] = useState<PublicExpert | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    const found = idFromAddress();
    const later = window.setTimeout(() => setId(found), 0);
    if (!found) {
      window.clearTimeout(later);
      const none = window.setTimeout(() => setMissing(true), 0);
      return () => window.clearTimeout(none);
    }
    apiFetch<PublicExpert>(`/api/public/experts/${encodeURIComponent(found)}`)
      .then(setData, () => setMissing(true));
    return () => window.clearTimeout(later);
  }, []);

  useEffect(() => {
    if (data) document.title = `${data.profile.name} · Wi`;
  }, [data]);

  return (
    <div className="flex min-h-dvh w-full flex-col bg-surface-page text-ink">
      <TopBar />
      {missing ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center">
          <p className="m-0 text-[17px] font-semibold">This profile isn&apos;t available</p>
          <p className="m-0 text-[14px] text-text-secondary">The link may be wrong, or the expert isn&apos;t taking people yet.</p>
          <a href="/" className="mt-2 text-[14px] font-medium text-brand-blue no-underline">Go to Wi</a>
        </div>
      ) : !data ? (
        <div className="flex flex-1 items-center justify-center"><Spinner size={24} className="text-text-muted" /></div>
      ) : (
        <ExpertPage id={data.id} address={data.slug || id} data={data} />
      )}
    </div>
  );
}

function TopBar() {
  return (
    <header className="sticky top-0 z-10 border-b border-border-subtle bg-surface-card/90 backdrop-blur">
      <div className="mx-auto flex h-14 w-full max-w-[1080px] items-center gap-2 px-4 sm:px-6">
        <a href="/" className="flex items-center gap-2 text-ink no-underline">
          <Logo size={22} />
          <span className="text-[15px] font-semibold tracking-[-0.01em]">Wi</span>
        </a>
        <span className="flex-1" />
        <a href="/" className="text-[13.5px] font-medium text-text-secondary no-underline hover:text-ink">Ask Wi anything</a>
      </div>
    </header>
  );
}

type Action = "chat" | "book";

// id: the expert's id (the API); address: what is in the page's URL - the name, or an old id link.
function ExpertPage({ id, address, data }: { id: string; address: string; data: PublicExpert }) {
  const session = useSession();
  const { profile } = data;
  const first = profile.first_name || profile.name;
  const [own, setOwn] = useState(false);
  const [asking, setAsking] = useState(false);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const signedIn = session.status === "ready";

  // The expert on their own page: no Chat / Book a call (you can't consult yourself).
  useEffect(() => {
    if (session.status !== "ready" || !session.isExpert) return;
    void getExpert().then((mine) => setOwn(mine?.id === id), () => {});
  }, [session, id]);

  const start = async (action: Action, text: string) => {
    if (!signedIn) {
      // Everyone who chats is a Wi user: sign up in the user app (WhatsApp - an existing
      // number signs into its account), then back here, where the question is sent.
      try { if (action === "chat" && text) window.sessionStorage.setItem(draftKey(id), text); } catch { /* private window */ }
      const back = `/experts/p/${encodeURIComponent(address)}?do=${action}`;
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- the user app, outside /experts
      window.location.assign(`/?signup&next=${encodeURIComponent(back)}`);
      return;
    }
    setBusy(action);
    setError("");
    try {
      const out = await apiJson<{ chat_id: string }>(`/api/experts/${encodeURIComponent(id)}/chats`, "POST", { question: text });
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- the user app, outside /experts
      window.location.assign(`/expert-chat?chat=${encodeURIComponent(out.chat_id)}${action === "book" ? "&book=1" : ""}`);
    } catch (e) {
      setBusy(null);
      setError(e instanceof ApiError && e.status === 409 ? `${first} isn't taking new chats right now.`
        : e instanceof ApiError && e.status === 422 ? "This is your own page." : "Something went wrong. Please try again.");
    }
  };

  // The chat link (?do=chat) and the book link (?do=book), shared by the expert, and the way
  // back from sign-up: open the question box, or send the question typed before signing up.
  useEffect(() => {
    if (session.status === "loading" || own) return;
    const params = new URLSearchParams(window.location.search);
    const action = params.get("do");
    if (action !== "chat" && action !== "book") return;
    window.history.replaceState(null, "", window.location.pathname);
    let draft = "";
    try {
      draft = window.sessionStorage.getItem(draftKey(id)) ?? "";
      window.sessionStorage.removeItem(draftKey(id));
    } catch { /* private window */ }
    const later = window.setTimeout(() => {
      if (action === "book" && signedIn) void start("book", BOOK_TEXT);
      else if (action === "chat" && signedIn && draft) void start("chat", draft);
      else if (action === "chat") { setQuestion(draft); setAsking(true); }
    }, 0);
    return () => window.clearTimeout(later);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the session is known
  }, [session.status, own]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(window.location.origin + window.location.pathname);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch { /* the address bar still has it */ }
  };

  const cheapest = [...profile.offerings].sort((a, b) => a.price_minor - b.price_minor)[0];

  const actions = own ? (
    <div className="flex flex-col gap-2">
      <p className="m-0 text-[13px] text-text-secondary">This is your public page. Share the link so people can reach you.</p>
      <button type="button" onClick={() => void copy()} className={primaryButton}>
        {copied ? <><CheckIcon size={16} />Link copied</> : <><LinkIcon size={16} />Copy link</>}
      </button>
    </div>
  ) : asking ? (
    <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); if (question.trim()) void start("chat", question.trim()); }}>
      <label htmlFor="ask" className="text-[13px] font-medium text-text-secondary">What would you like to ask {first}?</label>
      <textarea id="ask" autoFocus rows={3} maxLength={2000} value={question} onChange={(e) => setQuestion(e.target.value)}
                placeholder="Describe your question in a few lines"
                className="w-full resize-none rounded-lg border border-border-control bg-surface-card px-3 py-2.5 text-[15px] leading-6 text-ink outline-none focus:border-brand-blue" />
      <div className="flex gap-2">
        <button type="button" onClick={() => setAsking(false)} className={cn(secondaryButton, "flex-1")}>Cancel</button>
        <button type="submit" disabled={!question.trim() || busy !== null} className={cn(primaryButton, "flex-1")}>
          {busy === "chat" ? <Spinner size={16} /> : "Send"}
        </button>
      </div>
      {!signedIn && (
        <p className="m-0 text-center text-[12px] text-text-muted">
          Next: confirm your number on WhatsApp. Your question is sent right after.
        </p>
      )}
    </form>
  ) : (
    <div className="flex flex-col gap-2">
      <button type="button" disabled={busy !== null} onClick={() => void start("book", BOOK_TEXT)} className={primaryButton}>
        {busy === "book" ? <Spinner size={16} /> : <><CalendarIcon size={16} />Book a call</>}
      </button>
      <button type="button" disabled={busy !== null}
              onClick={() => setAsking(true)} className={secondaryButton}>
        <MessageCircleIcon size={16} />Chat
      </button>
      {!signedIn && session.status !== "loading" && (
        <p className="m-0 text-center text-[12px] text-text-muted">You&apos;ll confirm your number on WhatsApp first.</p>
      )}
    </div>
  );

  return (
    <main className="mx-auto w-full max-w-[1080px] flex-1 px-4 pb-32 pt-6 sm:px-6 lg:pb-16 lg:pt-12">
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_360px] lg:gap-12">
        <div className="flex min-w-0 flex-col gap-6">
          <section className="flex flex-col gap-5 sm:flex-row sm:items-center">
            {profile.avatar.url ? (
              // eslint-disable-next-line @next/next/no-img-element -- a Google photo URL
              <img src={profile.avatar.url} alt="" width={96} height={96} referrerPolicy="no-referrer"
                   className="size-20 shrink-0 rounded-full object-cover ring-4 ring-surface-card sm:size-24" />
            ) : (
              <span className="flex size-20 shrink-0 items-center justify-center rounded-full bg-ink text-[26px] font-semibold text-surface-card ring-4 ring-surface-card sm:size-24 sm:text-[30px]">
                {profile.avatar.initials}
              </span>
            )}
            <div className="flex min-w-0 flex-col gap-1.5">
              <h1 className="m-0 text-[26px] font-semibold leading-8 tracking-[-0.02em] sm:text-[32px] sm:leading-10">{profile.name}</h1>
              {profile.headline && <p className="m-0 text-[15px] leading-6 text-text-secondary sm:text-[16px]">{profile.headline}</p>}
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                {profile.verified && (
                  <span className="inline-flex items-center gap-1 rounded-pill bg-success-tint px-2.5 py-1 text-[12.5px] font-medium text-success-ink">
                    <ShieldCheckIcon size={13} />Verified by Wi
                  </span>
                )}
                {profile.city && <Fact>{profile.city}</Fact>}
                {profile.years_experience ? <Fact>{profile.years_experience}+ years</Fact> : null}
              </div>
            </div>
          </section>

          {profile.about && (
            <Panel title={`About ${first}`}>
              <p className="m-0 whitespace-pre-line text-[15px] leading-7 text-ink">{profile.about}</p>
            </Panel>
          )}

          {profile.expertises.length > 0 && (
            <Panel title="Can help with">
              <div className="flex flex-wrap gap-2">
                {profile.expertises.map((e) => (
                  <span key={e.id} className="inline-flex items-center gap-1.5 rounded-pill border border-border-subtle bg-surface-card px-3 py-1.5 text-[13.5px] font-medium">
                    <AwardIcon size={14} className="text-text-muted" />{e.name}
                  </span>
                ))}
              </div>
            </Panel>
          )}

          {data.links.length > 0 && (
            <Panel title={`Find ${first} online`}>
              <ul className="m-0 flex list-none flex-col p-0">
                {data.links.map((l, i) => (
                  <li key={l.url} className={cn(i > 0 && "border-t border-border-subtle")}>
                    <a href={l.url} target="_blank" rel="noopener noreferrer nofollow"
                       className="flex items-center gap-3 py-3 text-ink no-underline hover:text-ink">
                      <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-subtle text-text-secondary"><LinkIcon size={16} /></span>
                      <span className="flex min-w-0 flex-col">
                        <span className="truncate text-[14.5px] font-medium">{l.label || hostOf(l.url)}</span>
                        <span className="truncate text-[12.5px] text-text-muted">{l.title || hostOf(l.url)}</span>
                      </span>
                    </a>
                  </li>
                ))}
              </ul>
            </Panel>
          )}

          <Panel title="How it works">
            <ol className="m-0 grid list-none grid-cols-1 gap-4 p-0 sm:grid-cols-3">
              <Step icon={<MessageCircleIcon size={17} />} title="Ask" detail={`Write your question. You get an answer in the chat, in ${first}'s words.`} />
              <Step icon={<CalendarIcon size={17} />} title="Book" detail="Pick a call length and one of the open times." />
              <Step icon={<VideoIcon size={17} />} title="Talk" detail="Join the video call at your time. Reminders come on WhatsApp." />
            </ol>
          </Panel>
        </div>

        {/* The booking card: sticky beside the profile on a desktop. */}
        <aside className="lg:sticky lg:top-20 lg:self-start">
          <div className="flex flex-col gap-4 rounded-2xl border border-border-subtle bg-surface-card p-5 shadow-card">
            <div className="flex items-baseline justify-between gap-3">
              <h2 className="m-0 text-[16px] font-semibold">Book a call</h2>
              {cheapest && <span className="text-[13px] text-text-muted">from <span className="font-semibold text-ink">{cheapest.price}</span></span>}
            </div>
            {profile.offerings.length > 0 ? (
              <ul className="m-0 flex list-none flex-col gap-2 p-0">
                {profile.offerings.map((o) => (
                  <li key={o.duration_minutes} className="flex items-center justify-between rounded-lg border border-border-subtle px-3 py-2.5">
                    <span className="flex items-center gap-2 text-[14px]"><ClockIcon size={15} className="text-text-muted" />{minutes(o.duration_minutes)}</span>
                    <span className="text-[14.5px] font-semibold">{o.price}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="m-0 text-[13.5px] text-text-secondary">{first} hasn&apos;t set call prices yet. You can still chat.</p>
            )}
            {data.open_times.length > 0 && (
              <div className="flex flex-col gap-2">
                <p className="m-0 text-[12.5px] font-medium text-text-muted">Next open times · {minutes(data.open_minutes)}</p>
                <div className="flex flex-wrap gap-1.5">
                  {data.open_times.map((t) => (
                    <span key={t.starts_at} className="rounded-pill bg-surface-subtle px-2.5 py-1 text-[12.5px] font-medium">{t.label}</span>
                  ))}
                </div>
                <p className="m-0 text-[11.5px] text-text-muted">{data.timezone ? `${data.timezone} time. ` : ""}Confirmed when you book.</p>
              </div>
            )}
            <div className="hidden lg:block">{actions}</div>
            {error && <p role="alert" className="m-0 text-[13px] text-danger-text">{error}</p>}
          </div>
        </aside>
      </div>

      {/* A phone: the actions stay at the bottom of the screen. */}
      <div className="fixed inset-x-0 bottom-0 border-t border-border-subtle bg-surface-card/95 px-4 pb-4 pt-3 backdrop-blur lg:hidden">
        {actions}
      </div>
    </main>
  );
}

const primaryButton =
  "inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-brand-blue px-4 text-[15px] font-semibold text-white hover:opacity-90 disabled:opacity-60";
const secondaryButton =
  "inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-border-control bg-surface-card px-4 text-[15px] font-semibold text-ink hover:bg-surface-subtle disabled:opacity-60";

function minutes(n: number): string {
  return n % 60 === 0 ? `${n / 60} hr` : `${n} min`;
}

function hostOf(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; }
}

function Fact({ children }: { children: ReactNode }) {
  return <span className="rounded-pill bg-surface-subtle px-2.5 py-1 text-[12.5px] font-medium text-text-secondary">{children}</span>;
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3.5 rounded-2xl border border-border-subtle bg-surface-card p-5 sm:p-6">
      <h2 className="m-0 text-[15px] font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Step({ icon, title, detail }: { icon: ReactNode; title: string; detail: string }) {
  return (
    <li className="flex gap-3 sm:flex-col sm:gap-2.5">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-subtle text-ink">{icon}</span>
      <span className="flex flex-col gap-0.5">
        <span className="text-[14px] font-semibold">{title}</span>
        <span className="text-[13px] leading-5 text-text-secondary">{detail}</span>
      </span>
    </li>
  );
}
