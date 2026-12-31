"use client";
// A real chat with one expert (/expert-chat?chat=<id>), opened when Wi
// recommended that expert (one chat per expert, reused for a later problem),
// or from the expert's public page (/expert-chat?expert=<page name or id>
// [&book=1]): their chat if one is open, else an empty chat that the first
// message (or picking a call length) opens. The expert's name links back to
// their public page.
// It is the expert chat itself (lib/api/experts.ts): stored
// messages, replies from the expert or trained on them, and booking a call
// (pick a length, pick one of the offered times, pay, booked). Payment is a
// demo step until payments exist: the booking itself is the real (simulated)
// consultation, so nothing is charged.
import { CreditLine } from "@/components/Credits";
import { clearDraft, readDraft } from "@/lib/expertDraft";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useChatStore } from "@/components/wi/ChatStore";
import { Suspense, useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ArrowUpIcon, ChatMarkdown, CheckIcon, ChevronLeftIcon, Spinner, cn } from "@/components/ui";
import { AskedLine, ClarifyPanel } from "@/components/wi/ClarifyPanel";
import { buttonGhost, buttonPrimary, buttonSecondary } from "@/components/wi/parts";
import { useShellTitle } from "@/components/wi/ShellTitle";
import { ApiError } from "@/lib/api/client";
import {
  arrive,
  expertChatHref,
  expertProfileHref,
  getChat,
  getChatExpert,
  getExpertForChat,
  markRead,
  pickSlot,
  sendChatMessage,
  startConsultation,
  startExpertChat,
  type ChatDetail,
  type ChatMessage,
  type ExpertProfile,
  type ExpertOffering,
  type SlotOption,
} from "@/lib/api/experts";

type View = "chat" | "length" | "pay" | "done";
type Pick = { message: ChatMessage; option: SlotOption };

// The first message of a chat opened by picking a call length (no question yet).
const bookText = (minutes: number) => `Hi, I'd like to book a ${minutes}-min consultation.`;

const selectedChip = "bg-tint-selected text-brand-blue shadow-[inset_0_0_0_1.5px_var(--brand-blue)]";
const FAST_POLL_MS = 2000;
const SLOW_POLL_MS = 8000;

const newClientId = () => (typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `c${Date.now()}${Math.random()}`);

/** True while a reply is on its way: a pending bubble, or my message is the last word. */
function awaitingReply(messages: ChatMessage[]): boolean {
  const last = messages[messages.length - 1];
  return !!last && (last.status === "pending" || last.sender === "user");
}

/** The page: which chat is in the address (?chat=), read through the router so
 * moving between chats never reloads the app. Each chat is its own view (key). */
export default function ExpertChatPage() {
  return (
    <Suspense fallback={<Loading />}>
      <ChatFromAddress />
    </Suspense>
  );
}

function Loading() {
  return (
    <div className="flex justify-center py-20">
      <Spinner size={22} className="text-text-muted" />
    </div>
  );
}

function ChatFromAddress() {
  const params = useSearchParams();
  const chatId = params.get("chat") ?? "";
  const expert = params.get("expert") ?? "";
  const book = params.get("book") === "1";
  if (!chatId && expert) {
    return <ExpertChat key={`expert:${expert}`} chatId="" expert={expert} book={book} />;
  }
  if (!chatId) {
    return (
      <div className="flex flex-col items-start gap-3 px-4 py-8 sm:px-8">
        <p className="m-0 text-sm text-text-secondary">This chat doesn&apos;t exist. Experts appear here when Wi recommends one.</p>
        <Link href="/" className={buttonSecondary}>
          Back to Wi
        </Link>
      </div>
    );
  }
  return <ExpertChat key={chatId} chatId={chatId} book={book} />;
}

function ExpertChat({ chatId, expert = "", book }: {
  chatId: string; expert?: string; book: boolean;
}) {
  const router = useRouter();
  // What this chat had when you left it (ChatStore): shown at once, then refreshed.
  const { expertChat, keepExpertChat } = useChatStore();
  const cached = chatId ? expertChat(chatId) : undefined;
  const [profile, setProfile] = useState<ExpertProfile | null>(cached?.profile ?? null);
  const [messages, setMessages] = useState<ChatMessage[]>(cached?.messages ?? []);
  // Read with the chat when it opens: whether the expert replies in person here (owner, 2026-12-31).
  const [answering, setAnswering] = useState<ChatDetail["twin"]>(undefined);
  const [failed, setFailed] = useState<string | null>(null);
  // The question typed on the expert's public page (lib/expertDraft.ts). The visitor already
  // pressed Ask, so it is sent by itself once the chat is ready (owner, 2026-12-19), once:
  // send() clears the stored draft, so a reload or Back never sends it twice.
  // Read once, in the browser (this page renders only there: it waits for the address).
  const [draft, setDraft] = useState("");
  const pending = useRef<string | null>(typeof window === "undefined" ? null : readDraft(expert || undefined) || null);
  const [sending, setSending] = useState(false);
  const [view, setView] = useState<View>("chat");
  const [pick, setPick] = useState<Pick | null>(null);
  const [booked, setBooked] = useState<ChatMessage | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // Came from "Book a consultation" on Wi's card: open the booking step once there is a chat to book in.
  const [wantsBooking, setWantsBooking] = useState(book);
  // No chat yet (from the public page): the expert's id, for the first message to open one.
  const [expertId, setExpertId] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const readSeq = useRef(0);

  const first = profile?.first_name ?? "";
  // One header (owner, 2026-12-18): the expert's name links to their page, Book a consultation at the right.
  const canBookNow = (!!chatId || !!expertId) && !!profile?.offerings.length;
  const bookNow = useCallback(() => setView("length"), []);
  useShellTitle(profile?.name ?? "", profile?.headline ?? undefined, profile?.avatar.initials, undefined, {
    href: profile?.slug ? expertProfileHref(profile.slug) : undefined,
    actionLabel: canBookNow && view === "chat" ? "Book a consultation" : undefined,
    onAction: bookNow,
  });

  // Keep what this chat shows for the next visit to it.
  useEffect(() => {
    if (chatId) keepExpertChat(chatId, { messages, profile });
  }, [chatId, messages, profile, keepExpertChat]);

  // The expert's public profile: the header, the side panel and the call prices.
  useEffect(() => {
    if (!chatId) return;
    let live = true;
    getChatExpert(chatId).then(
      (p) => live && setProfile(p),
      (e) => live && setFailed(e instanceof ApiError && e.status === 404 ? "This chat doesn't exist." : "Couldn't open this chat. Please try again."),
    );
    return () => {
      live = false;
    };
  }, [chatId]);

  // From the public page: straight into the chat already open with this expert, else
  // an empty chat with their profile (nothing is created until the first message).
  useEffect(() => {
    if (chatId || !expert) return;
    let live = true;
    getExpertForChat(expert).then(
      (found) => {
        if (!live) return;
        if (found.chat_id) {
          router.replace(expertChatHref(found.chat_id) + (book ? "&book=1" : ""));
        }
        else {
          setExpertId(found.id);
          setProfile(found.profile);
        }
      },
      (e) => live && setFailed(
        e instanceof ApiError && e.status === 422 ? "This is your own page: people chat with you from it."
          : e instanceof ApiError && e.status === 404 ? "This expert isn't available."
            : "Couldn't open this chat. Please try again.",
      ),
    );
    return () => {
      live = false;
    };
  }, [chatId, expert, book, router]);

  /** The first message opens the chat; then the page is that chat's own address. */
  const open = async (text: string, shown: ChatMessage[]): Promise<string> => {
    const id = await startExpertChat(expertId, text);
    keepExpertChat(id, { messages: shown, profile });   // the new chat shows the question at once
    router.replace(expertChatHref(id));
    return id;
  };

  const refresh = useCallback(async (id: string) => {
    const detail = await getChat(id);
    setMessages(detail.messages);
    if (detail.messages.at(-1)?.meta.credits) window.dispatchEvent(new Event("wi:credits"));
    setAnswering(detail.twin);
    const last = detail.messages[detail.messages.length - 1];
    if (last && last.seq > readSeq.current && document.visibilityState === "visible") {
      readSeq.current = last.seq;
      void markRead(id, last.seq).catch(() => {});
    }
  }, []);

  // Open the chat: the first arrival starts the expert's first reply (idempotent).
  useEffect(() => {
    if (!chatId) return;
    let live = true;
    void (async () => {
      try {
        await refresh(chatId);
        await arrive(chatId).catch(() => null);
        if (live) await refresh(chatId);
      } catch {
        if (live) setFailed("Couldn't open this chat. Please try again.");
      }
    })();
    return () => {
      live = false;
    };
  }, [chatId, refresh]);

  // New messages: quickly while a reply or the offered times are on their way, slowly otherwise.
  const waiting = awaitingReply(messages);
  useEffect(() => {
    if (!chatId) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh(chatId).catch(() => {});
    }, waiting ? FAST_POLL_MS : SLOW_POLL_MS);
    return () => window.clearInterval(timer);
  }, [chatId, waiting, refresh]);

  useEffect(() => {
    if (view === "chat") endRef.current?.scrollIntoView({ block: "end" });
  }, [messages.length, view]);

  const send = async (text: string) => {
    if (!text.trim() || sending || (!chatId && !expertId)) return;
    setSending(true);
    clearDraft();
    setNotice(null);
    try {
      {
        const clientId = newClientId();
        const local: ChatMessage = {
          id: clientId, seq: Number.MAX_SAFE_INTEGER, sender: "user", kind: "text", body: text, meta: {},
          status: "pending", created_at: new Date().toISOString(), mine: true, client_id: clientId,
        };
        setMessages((m) => [...m, local]);
        if (!chatId) {
          await open(text, [local]);
          return;
        }
        await sendChatMessage(chatId, text, clientId);
        await refresh(chatId);
      }
    } catch (e) {
      if (!chatId) setMessages([]);
      setDraft(text);
      setNotice(e instanceof ApiError ? e.message : "That didn't send. Please try again.");
      if (chatId) void refresh(chatId).catch(() => {});
    } finally {
      setSending(false);
    }
  };

  // Send the Ask question as soon as there is a chat (or an expert to open one with).
  const ready = !!chatId || !!expertId;
  useEffect(() => {
    if (!ready || pending.current === null) return;
    const text = pending.current;
    pending.current = null;
    void send(text);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the chat is ready
  }, [ready]);

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setDraft("");
    void send(text);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  };

  const askForTimes = async (offering: ExpertOffering) => {
    if (!chatId && !expertId) return;
    setView("chat");
    try {
      if (!chatId) {
        // No chat yet: the call request opens it, then the times follow in it.
        const id = await startExpertChat(expertId, bookText(offering.duration_minutes));
        await startConsultation(id, offering.duration_minutes);
        router.replace(expertChatHref(id));
        return;
      }
      await startConsultation(chatId, offering.duration_minutes);
      await refresh(chatId);
    } catch (e) {
      setNotice(e instanceof ApiError ? e.message : "Couldn't ask for times. Please try again.");
    }
  };

  if (wantsBooking && (chatId || expertId) && profile?.offerings.length) {
    setWantsBooking(false);
    setView("length");
  }

  if (failed) {
    return (
      <div className="flex flex-col items-start gap-3 px-4 py-8 sm:px-8">
        <p className="m-0 text-sm text-text-secondary">{failed}</p>
        <Link href="/" className={buttonSecondary}>
          Back to Wi
        </Link>
      </div>
    );
  }
  if (!profile) {
    return (
      <div className="flex justify-center py-20">
        <Spinner size={22} className="text-text-muted" />
      </div>
    );
  }

  const offering = profile.offerings[0] ?? null;
  const hasBooking = messages.some((m) => m.kind === "system" && m.meta.event === "booked");
  const canBook = (!!chatId || !!expertId) && profile.offerings.length > 0;
  const profileHref = profile.slug ? expertProfileHref(profile.slug) : null;
  // The assistant gave its answer (or its 10th message): free text closes and the user
  // books a consultation to continue (owner, 2026-12-30). Booked: they can write again.
  // The expert writing here themselves opens it again (owner, 2026-12-31).
  const doneAt = messages.findLastIndex((m) => m.kind === "system" && m.meta.event === "twin_done");
  const expertWroteAfter = doneAt >= 0 && messages.slice(doneAt + 1).some((m) => m.sender === "expert");
  const closed = doneAt >= 0 && !hasBooking && !expertWroteAfter && (answering?.chat_enabled ?? true);
  // The expert turned their assistant off (or took over): they reply themselves; say so above the box.
  const inPerson = !!answering && !answering.effective && !closed;
  // Its clarifying questions, asked above the message box until answered (the way Wi asks).
  const last = messages[messages.length - 1];
  const asking = !closed && !waiting && last && last.sender === "twin" && last.status === "done"
    && last.meta.questions?.length ? last : undefined;

  return (
    <div className="flex min-h-0 flex-1">
      <section aria-label={view === "chat" ? `Chat with ${first}` : "Book a consultation"} className="flex min-w-0 flex-1 flex-col">
        {view === "chat" && (
          <>
            <div className="flex-1 overflow-y-auto">
              <div className="mx-auto flex w-full max-w-[680px] flex-col gap-5 px-4 pb-4 pt-6 sm:px-6">
                {!chatId && messages.length === 0 && <NewChatIntro profile={profile} href={profileHref} canBook={canBook} onBook={() => setView("length")} />}
                {messages.map((m) => (
                  <MessageRow
                    key={m.client_id ?? m.id}
                    message={m}
                    first={first}
                    asking={m === asking}
                    onBook={canBook && !hasBooking && !closed ? () => setView("length") : undefined}
                    onPick={(option) => {
                      setPick({ message: m, option });
                      setView("pay");
                    }}
                  />
                ))}
                {waiting && chatId && (
                  <span className="stepline" aria-live="polite">
                    <Spinner size={13} /> {first} is replying…
                  </span>
                )}
                {notice && (
                  <p className="m-0 text-[13px] text-danger-text" role="alert">
                    {notice}
                  </p>
                )}
                <div ref={endRef} />
              </div>
            </div>
            <div className="sticky bottom-0 bg-surface-card px-4 pb-4 pt-2 sm:px-6">
              {closed ? (
                <div className="mx-auto flex max-w-[680px] justify-center py-2">
                  {canBook && (
                    <button type="button" onClick={() => setView("length")} className={cn(buttonPrimary, "rounded-pill")}>
                      Book a consultation
                    </button>
                  )}
                </div>
              ) : (
                <>
                  {asking?.meta.questions && (
                    <div className="mx-auto flex max-w-[680px] flex-col">
                      <ClarifyPanel key={asking.id} questions={asking.meta.questions} disabled={sending} who={first}
                                    onSubmit={(text) => void send(text)} />
                    </div>
                  )}
                  {inPerson && (
                    <p className="mx-auto m-0 mb-1.5 max-w-[680px] text-center text-xs text-text-muted">{first} will reply personally.</p>
                  )}
                <form
                  onSubmit={submit}
                  className="mx-auto flex max-w-[680px] items-end gap-2 rounded-[20px] border border-border-control bg-surface-card py-2 pl-4 pr-2.5 focus-within:border-text-muted"
                >
                  <label htmlFor="expert-message" className="sr-only">
                    Message {first}
                  </label>
                  <textarea
                    id="expert-message"
                    rows={chatId ? 1 : 2}
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={onKeyDown}
                    placeholder={chatId ? `Message ${first}` : `Ask ${first} your question`}
                    maxLength={4000}
                    className="max-h-48 min-h-9 flex-1 resize-none bg-transparent py-1.5 text-base leading-[22px] text-ink outline-none [field-sizing:content] placeholder:text-text-muted sm:text-[15px]"
                  />
                  <button
                    type="submit"
                    aria-label="Send"
                    disabled={!draft.trim() || sending}
                    className="flex size-[34px] shrink-0 items-center justify-center rounded-pill bg-brand-blue text-white hover:bg-brand-blue-hover disabled:bg-surface-sunk disabled:text-text-muted"
                  >
                    <ArrowUpIcon size={16} strokeWidth={2.4} />
                  </button>
                </form>
                </>
              )}
              <p className="m-0 mx-auto mt-2 max-w-[680px] text-center text-xs text-text-muted">{first} reads this chat before your consultation.</p>
            </div>
          </>
        )}

        {view === "length" && (
          <PickLength first={first} offerings={profile.offerings} onBack={() => setView("chat")} onPick={(o) => void askForTimes(o)} />
        )}

        {view === "pay" && pick && chatId && (
          <Pay
            first={first}
            name={profile.name}
            pick={pick}
            offering={profile.offerings.find((o) => o.duration_minutes === pick.message.meta.duration) ?? offering}
            onBack={() => setView("chat")}
            onPaid={async () => {
              try {
                const out = await pickSlot(chatId, pick.message.id, pick.option.id);
                setBooked(out.booked);
                setView("done");
              } catch (e) {
                setNotice(
                  e instanceof ApiError && e.code === "slot_taken"
                    ? "That time was just taken. New times are in the chat."
                    : e instanceof ApiError && e.code === "calendar_unavailable"
                      ? "We couldn't check the expert's calendar just now. Nothing was booked or charged. Please try again in a minute."
                    : e instanceof ApiError
                      ? e.message
                      : "That didn't go through. Please try again.",
                );
                setView("chat");
              } finally {
                await refresh(chatId).catch(() => {});
              }
            }}
          />
        )}

        {view === "done" && pick && (
          <Booked first={first} label={pick.option.label} line={booked?.body ?? ""} onDone={() => setView("chat")} />
        )}
      </section>

      <aside aria-label={`About ${first}`} className="hidden w-[300px] shrink-0 flex-col gap-[18px] border-l border-border-subtle bg-surface-page p-5 xl:flex">
        <div className="flex items-center gap-3">
          <ExpertAvatar profile={profile} size="size-12 text-base" />
          <div className="flex min-w-0 flex-col gap-0.5">
            {profileHref ? (
              <a href={profileHref} className="text-sm font-semibold text-ink hover:underline">
                {profile.name}
              </a>
            ) : (
              <span className="text-sm font-semibold">{profile.name}</span>
            )}
            <span className="text-xs text-text-muted">
              {[profile.verified ? "Verified by Wi" : null, profile.years_experience ? `${profile.years_experience} years` : null, profile.city]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </div>
        </div>
        {profile.about && <p className="m-0 line-clamp-6 text-[13px] leading-[18px] text-text-secondary">{profile.about}</p>}
        {profileHref && (
          <a href={profileHref} className={cn(buttonSecondary, "w-full justify-center")}>
            View full profile
          </a>
        )}
        {offering && (
          <div className="flex flex-col gap-2.5 rounded-xl border border-border-subtle bg-surface-card p-3.5">
            <span className="text-[13px] font-semibold">
              {offering.price} · {offering.duration_minutes}-min consultation
            </span>
            {/* Book a consultation is in the header (one button on every screen size). */}
            {hasBooking ? (
              <span className="text-xs text-success">Consultation booked. Details are in the chat.</span>
            ) : (
              <span className="text-xs text-text-muted">
                {profile.offerings.length > 1 ? `Also ${profile.offerings.slice(1).map((o) => `${o.duration_minutes} min`).join(", ")}.` : "Video consultation."}
              </span>
            )}
          </div>
        )}
        {profile.expertises.length > 0 && (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-text-muted">Helps with</span>
            <div className="flex flex-wrap gap-1.5">
              {profile.expertises.map((x) => (
                <span key={x.id} className="inline-flex h-6 items-center rounded-pill bg-surface-subtle px-2.5 text-xs text-text-secondary">
                  {x.name}
                </span>
              ))}
            </div>
          </div>
        )}
      </aside>
    </div>
  );
}

function ExpertAvatar({ profile, size }: { profile: ExpertProfile; size: string }) {
  if (profile.avatar.url) {
    // eslint-disable-next-line @next/next/no-img-element -- a Google photo URL
    return <img src={profile.avatar.url} alt="" referrerPolicy="no-referrer" className={cn("shrink-0 rounded-pill object-cover", size)} />;
  }
  return (
    <span className={cn("flex shrink-0 items-center justify-center rounded-pill bg-surface-sunk font-semibold text-text-secondary", size)}>
      {profile.avatar.initials}
    </span>
  );
}

/** Before the first message (from the public page): who you're about to ask, and the two ways in. */
function NewChatIntro({ profile, href, canBook, onBook }: { profile: ExpertProfile; href: string | null; canBook: boolean; onBook: () => void }) {
  const first = profile.first_name || profile.name;
  return (
    <div className="flex flex-col items-center gap-3 py-6 text-center">
      <ExpertAvatar profile={profile} size="size-16 text-xl" />
      <div className="flex flex-col gap-1">
        <span className="text-lg font-semibold leading-6">{profile.name}</span>
        {profile.headline && <span className="text-[13px] text-text-secondary">{profile.headline}</span>}
      </div>
      <p className="m-0 max-w-[420px] text-[13px] leading-5 text-text-secondary">
        Ask {first} your question below. {first} replies here, and you can book a consultation any time.
      </p>
      <div className="flex flex-wrap justify-center gap-2">
        {canBook && (
          <button type="button" onClick={onBook} className={cn(buttonPrimary, "rounded-pill")}>
            Book a consultation
          </button>
        )}
        {href && (
          <a href={href} className={cn(buttonSecondary, "rounded-pill")}>
            View profile
          </a>
        )}
      </div>
    </div>
  );
}

function MessageRow({ message: m, first, asking, onBook, onPick }: {
  message: ChatMessage; first: string; asking: boolean; onBook?: () => void; onPick: (o: SlotOption) => void;
}) {
  if (m.sender === "user") {
    return (
      <div className={cn("max-w-[80%] self-end whitespace-pre-wrap break-words rounded-xl bg-surface-subtle px-3.5 py-2.5 text-sm leading-[21px]", m.status === "pending" && "opacity-70")}>
        {m.body}
      </div>
    );
  }
  if (m.kind === "system") {
    const isBooked = m.meta.event === "booked";
    return (
      <span className={cn("inline-flex items-center gap-1.5 self-center rounded-pill px-3 py-1 text-xs", isBooked ? "bg-success-tint font-medium text-success" : "bg-surface-subtle text-text-secondary")}>
        {isBooked && <CheckIcon size={12} strokeWidth={2.5} />}
        {m.body}
      </span>
    );
  }
  if (m.status === "pending" && !m.body) return null;   // the "is replying" line stands for it
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-xs text-text-muted">{first}</span>
      {m.kind === "slots" ? (
        m.body && <p className="answer m-0 whitespace-pre-wrap">{m.body}</p>
      ) : m.meta.questions?.length ? (
        <>
          {m.meta.lead && <ChatMarkdown text={m.meta.lead} className="answer text-ink" />}
          <AskedLine questions={m.meta.questions} waiting={asking} who={first} />
        </>
      ) : (
        m.body && <ChatMarkdown text={m.body} className="answer text-ink" />
      )}
      <CreditLine receipt={m.meta.credits} />
      {m.sender === "twin" && m.meta.offer_one_to_one && onBook && (
        <button type="button" onClick={onBook} className={cn(buttonPrimary, "mt-1 self-start rounded-pill")}>
          Book a consultation
        </button>
      )}
      {m.kind === "slots" && !!m.meta.options?.length && (
        <SlotsCard options={m.meta.options} picked={m.meta.picked ?? null} onPick={onPick} />
      )}
    </div>
  );
}

/** The three times offered in the chat; once one is picked the card shows it. */
function SlotsCard({ options, picked, onPick }: { options: SlotOption[]; picked: string | null; onPick: (o: SlotOption) => void }) {
  const [chosen, setChosen] = useState(options[0]);
  if (picked) {
    const done = options.find((o) => o.id === picked);
    return <span className="text-[13px] text-text-secondary">Picked: {done?.label ?? "a time"}</span>;
  }
  return (
    <div className="mt-1 flex max-w-[460px] flex-col gap-2.5 rounded-xl border border-border-subtle bg-surface-card p-3">
      <div className="flex flex-wrap gap-1.5">
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            aria-pressed={o.id === chosen.id}
            onClick={() => setChosen(o)}
            className={cn("inline-flex min-h-9 items-center rounded-pill px-3 text-[13px] font-medium sm:min-h-8", o.id === chosen.id ? selectedChip : "bg-surface-subtle text-ink hover:bg-surface-sunk")}
          >
            {o.label}
          </button>
        ))}
      </div>
      <button type="button" onClick={() => onPick(chosen)} className={cn(buttonPrimary, "self-start")}>
        Book {chosen.label}
      </button>
    </div>
  );
}

function StepHeader({ onBack, back, title, sub }: { onBack: () => void; back: string; title: string; sub: string }) {
  return (
    <div className="flex flex-col gap-3">
      <button type="button" onClick={onBack} className={cn(buttonGhost, "-ml-2 self-start px-2")}>
        <ChevronLeftIcon size={16} /> {back}
      </button>
      <div className="flex flex-col gap-1">
        <h2 className="m-0 text-[22px] font-semibold leading-7 tracking-[-0.02em]">{title}</h2>
        <p className="m-0 text-[13px] text-text-secondary">{sub}</p>
      </div>
    </div>
  );
}

function PickLength({ first, offerings, onBack, onPick }: { first: string; offerings: ExpertOffering[]; onBack: () => void; onPick: (o: ExpertOffering) => void }) {
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="flex w-full max-w-[680px] flex-col gap-5 px-4 py-6 sm:px-8">
        <StepHeader onBack={onBack} back="Back to chat" title={`Book a consultation with ${first}`} sub={`Pick a length; ${first} then offers three times in the chat.`} />
        <div className="flex flex-col gap-2">
          {offerings.map((o) => (
            <button
              key={o.duration_minutes}
              type="button"
              onClick={() => onPick(o)}
              className="flex items-center gap-3 rounded-xl border border-border-subtle bg-surface-card p-3.5 text-left hover:bg-surface-page"
            >
              <span className="flex-1 text-[13px] font-semibold">{o.duration_minutes}-min video call</span>
              <span className="text-[13px] font-semibold">{o.price}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

const PAY_OPTIONS = [
  { key: "upi", title: "UPI", sub: "Google Pay, PhonePe, Paytm or any UPI app" },
  { key: "card", title: "Card", sub: "Debit or credit card" },
  { key: "netbanking", title: "Netbanking", sub: "All major banks" },
] as const;

function Pay({
  first,
  name,
  pick,
  offering,
  onBack,
  onPaid,
}: {
  first: string;
  name: string;
  pick: Pick;
  offering: ExpertOffering | null;
  onBack: () => void;
  onPaid: () => Promise<void>;
}) {
  const [method, setMethod] = useState<string>("upi");
  const [busy, setBusy] = useState(false);
  const price = offering?.price ?? "";
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="flex w-full max-w-[680px] flex-col gap-5 px-4 py-6 sm:px-8">
        <StepHeader onBack={onBack} back="Back to chat" title={price ? `Pay ${price}` : "Confirm your consultation"} sub={`${pick.option.label} with ${name}.`} />
        <div role="radiogroup" aria-label="Pay with" className="flex flex-col gap-2">
          {PAY_OPTIONS.map((o) => (
            <button
              key={o.key}
              type="button"
              role="radio"
              aria-checked={method === o.key}
              onClick={() => setMethod(o.key)}
              className={cn("flex items-center gap-3 rounded-xl border bg-surface-card p-3.5 text-left", method === o.key ? "border-brand-blue" : "border-border-subtle hover:bg-surface-page")}
            >
              <span aria-hidden="true" className={cn("size-[18px] shrink-0 rounded-pill border-[1.5px]", method === o.key ? "border-[5px] border-brand-blue" : "border-border-control")} />
              <span className="flex flex-col">
                <span className="text-[13px] font-semibold">{o.title}</span>
                <span className="text-xs text-text-muted">{o.sub}</span>
              </span>
            </button>
          ))}
        </div>
        <div className="flex flex-col gap-2 rounded-xl border border-border-subtle bg-surface-card p-4 text-[13px]">
          <div className="flex justify-between gap-3">
            <span className="text-text-secondary">Call with {first}{offering ? ` · ${offering.duration_minutes} min` : ""}</span>
            <span className="text-right">{pick.option.label}</span>
          </div>
          {price && (
            <div className="flex justify-between font-semibold">
              <span>Total</span>
              <span>{price}</span>
            </div>
          )}
        </div>
        <p className="m-0 rounded-md bg-warning-tint px-3 py-2 text-[13px] text-warning-ink">Payments aren&apos;t live yet: nothing is charged.</p>
        <button
          type="button"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            await onPaid();
            setBusy(false);
          }}
          className={cn(buttonPrimary, "self-start rounded-pill px-6")}
        >
          {busy ? "Booking…" : price ? `Pay ${price}` : "Book"}
        </button>
      </div>
    </div>
  );
}

function Booked({ first, label, line, onDone }: { first: string; label: string; line: string; onDone: () => void }) {
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="flex w-full max-w-[680px] flex-col gap-5 px-4 py-8 sm:px-8">
        <span className="inline-flex h-[22px] items-center gap-1 self-start rounded-pill bg-success-tint px-2 text-xs font-medium text-success">
          <CheckIcon size={12} strokeWidth={2.5} /> Booked
        </span>
        <h2 className="m-0 text-[22px] font-semibold leading-7 tracking-[-0.02em]">
          {label} with {first}
        </h2>
        <div className="flex flex-col">
          {[line || "Your call is booked", `${first} has your chat and will read it before the call`, "Nothing is charged while payments aren't live"].map((r) => (
            <div key={r} className="flex min-h-12 items-center gap-3 border-b border-border-subtle text-[13px]">
              <span className="g g-done" aria-hidden="true" />
              {r}
            </div>
          ))}
        </div>
        <button type="button" onClick={onDone} className={cn(buttonPrimary, "self-start rounded-pill px-6")}>
          Back to chat with {first}
        </button>
      </div>
    </div>
  );
}
