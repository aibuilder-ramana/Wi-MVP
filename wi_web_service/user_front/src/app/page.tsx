"use client";
// Chat with Wi: the same conversation as WhatsApp (wi_web_service/api/chat.py).
// A message is answered by the same agent; Wi's buttons send their id back, so
// a tap here goes exactly to its item, as on WhatsApp. Messages sent on
// WhatsApp show up here too (read again every POLL_MS while the tab is open).
import { Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useShellTitle } from "@/components/wi/ShellTitle";
import { ArrowDownIcon, ArrowUpIcon, ChatMarkdown, CheckIcon, CopyIcon, GoogleMark, Spinner, cn } from "@/components/ui";
import { useChatScroll } from "@/components/wi/useChatScroll";
import { nextKey, useChatStore, type WiChatMessage } from "@/components/wi/ChatStore";
import Link from "next/link";
import { buttonSecondary } from "@/components/wi/parts";
import { useWaiting } from "@/components/wi/WaitingContext";
import { ApiError } from "@/lib/api/client";
import { GOOGLE_SIGN_IN, getWiHistory, sendToWi, type ExpertCard, type WiButton, type WiWaitingItem } from "@/lib/api/wi";
import { EXPERT_CHATS_CHANGED, expertChatHref } from "@/lib/api/experts";
import { isMember, useChatter } from "@/components/wi/ChatterContext";

const POLL_MS = 20_000;
const SUGGESTIONS = [
  "What's on my calendar today?",
  "Anything important in my email?",
  "Remind me to call mom at 7 pm",
  "Find me an expert for my back pain",
];
// Before signing in there's no Gmail or Calendar to ask about.
const GUEST_SUGGESTIONS = [
  "Back pain after sitting",
  "A tax notice I don't understand",
  "My child struggles with maths",
  "Switching careers at 35",
];
// A message typed when the free messages ran out waits here through Google sign-in,
// and is back in the box afterwards (this tab only).
const PENDING_KEY = "wi.pending";

function readPending(): string {
  try {
    return window.sessionStorage.getItem(PENDING_KEY) ?? "";
  } catch {
    return "";
  }
}

function writePending(text: string): void {
  try {
    if (text) window.sessionStorage.setItem(PENDING_KEY, text);
    else window.sessionStorage.removeItem(PENDING_KEY);
  } catch {
    // private window or blocked storage: the message just isn't kept
  }
}

type ChatMessage = WiChatMessage;

function greeting(): string {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

/** The server's messages, keeping the buttons (and whether they were used) of messages already on screen. */
function mergeHistory(server: { role: "user" | "wi"; text: string; expert?: ExpertCard }[], local: ChatMessage[]): ChatMessage[] {
  const kept = new Map(local.filter((m) => m.buttons?.length).map((m) => [`${m.role}:${m.text}`, m]));
  return server.map((m) => {
    const same = kept.get(`${m.role}:${m.text}`);
    return { key: same?.key ?? nextKey(), role: m.role, text: m.text, buttons: same?.buttons, used: same?.used, expert: m.expert };
  });
}

/** The page: which web chat is in the address (?c=), read through the router so
 * moving between chats never reloads the app. No ?c=: a new problem - the
 * first message creates the chat. Each chat is its own view (key). */
export default function WiChatPage() {
  return (
    <Suspense fallback={null}>
      <ChatFromAddress />
    </Suspense>
  );
}

function ChatFromAddress() {
  const conversation = useSearchParams().get("c");
  return <WiChat key={conversation ?? "new"} conversation={conversation} />;
}

function WiChat({ conversation }: { conversation: string | null }) {
  const router = useRouter();
  const { items, refresh } = useWaiting();
  // Kept by the app frame for the whole visit: back from an expert chat, the conversation is already here.
  // What this chat had when you left it (ChatStore): shown at once, then refreshed.
  const { wiChat, keepWiChat, chats, refreshChats } = useChatStore();
  const cacheKey = conversation ?? "new";
  const cached = wiChat(cacheKey);
  const [messages, setMessages] = useState<ChatMessage[]>(cached?.messages ?? []);
  const [loaded, setLoaded] = useState(cached?.loaded ?? conversation === null);
  const messagesRef = useRef(messages);
  useEffect(() => {
    messagesRef.current = messages;
    keepWiChat(cacheKey, { messages, loaded });
  }, [cacheKey, messages, loaded, keepWiChat]);
  const chat = conversation ? chats.find((c) => c.id === conversation) : undefined;
  useShellTitle(conversation ? chat?.title ?? "" : "New problem");
  const [sending, setSending] = useState(false);
  const [draft, setDraft] = useState("");
  const { me, setFreeLeft } = useChatter();
  const name = isMember(me) ? me?.name ?? null : null;
  // A guest (or a visitor) who used the free messages: sign in to go on.
  const signInNeeded = !!me && !isMember(me) && me.free_left === 0;
  const [failed, setFailed] = useState(false);   // the earlier messages couldn't be read
  const { scrollRef, pinRef, atBottom, viewHeight, toBottom, pinOnNextRender, afterMessages, followIfAtBottom, restore } = useChatScroll();
  // Set by your first message in this visit: from then on your latest turn is at least one screen tall.
  const [turnPinned, setTurnPinned] = useState(false);
  const sendingRef = useRef(false);

  // Signed in again after the free messages: the waiting message is back in the box.
  const member = isMember(me);
  useEffect(() => {
    if (!member) return;
    const pending = readPending();
    if (!pending) return;
    writePending("");
    const timer = window.setTimeout(() => setDraft((d) => d || pending), 0);
    return () => window.clearTimeout(timer);
  }, [member]);

  const load = useCallback(async () => {
    if (sendingRef.current) return;     // the reply on its way would be overwritten
    if (conversation === null) {        // a new problem: nothing to read yet
      setLoaded(true);
      return;
    }
    try {
      const server = await getWiHistory(conversation);
      if (!sendingRef.current) {
        let grew = false;
        setMessages((local) => {
          grew = server.length > local.length;
          return mergeHistory(server, local);
        });
        if (grew) followIfAtBottom();      // e.g. a message from WhatsApp: follow it only from the bottom
      }
      setFailed(false);
    } catch {
      setFailed(true);
    } finally {
      setLoaded(true);
    }
  }, [conversation, followIfAtBottom]);

  useEffect(() => {
    const first = window.setTimeout(() => void load(), 0);
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, POLL_MS);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, [load]);

  // Back on a chat: where you were (the scroll is kept when you leave it).
  useLayoutEffect(() => {
    const el = scrollRef.current;
    if (cached?.scrollTop !== undefined && messages.length > 0) restore(cached.scrollTop);
    return () => {
      if (el) keepWiChat(cacheKey, { scrollTop: el.scrollTop });
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per visit to the page
  }, []);

  // Opening the chat lands on the latest message; sending pins yours near the top.
  useLayoutEffect(() => {
    afterMessages(messages.length);
  }, [messages.length, afterMessages]);

  const send = useCallback(
    async (text: string, shown: string = text) => {
      if (sendingRef.current || !text.trim()) return;
      sendingRef.current = true;
      setSending(true);
      pinOnNextRender();
      setTurnPinned(true);
      setMessages((m) => [...m, { key: nextKey(), role: "user", text: shown }]);
      try {
        const reply = await sendToWi(text, conversation);
        const next = [...messagesRef.current, ...reply.messages.map((r) => ({ key: nextKey(), role: "wi" as const, text: r.text, buttons: r.buttons, expert: r.expert }))];
        setMessages(next);
        if (conversation === null && reply.chat?.id) {
          // The first message made this problem's chat: carry the conversation over and open it.
          keepWiChat(reply.chat.id, { messages: next, loaded: true });
          keepWiChat("new", { messages: [], loaded: true });
          router.replace(`/?c=${encodeURIComponent(reply.chat.id)}`);
        }
        refreshChats();
        // A recommendation opens a chat with that expert: the menu's Experts shows it now.
        if (reply.messages.some((r) => r.expert?.chat_id)) window.dispatchEvent(new Event(EXPERT_CHATS_CHANGED));
        if (typeof reply.free_left === "number") setFreeLeft(reply.free_left);
      } catch (error) {
        if (error instanceof ApiError && error.code === "sign_in_required") {
          setMessages((m) => m.slice(0, -1));   // not sent: it stays in the box below
          setDraft(shown);
          writePending(shown);
          setFreeLeft(0);
          return;
        }
        const text = error instanceof ApiError ? error.message : "Wi couldn't answer just now. Please try again in a moment.";
        setMessages((m) => [...m, { key: nextKey(), role: "wi", text, error: true }]);
      } finally {
        sendingRef.current = false;
        setSending(false);
        void refresh();
      }
    },
    [refresh, setFreeLeft, pinOnNextRender, conversation, keepWiChat, router, refreshChats],
  );

  const tap = (message: ChatMessage, button: WiButton) => {
    if (sendingRef.current) return;
    setMessages((m) => m.map((x) => (x.key === message.key ? { ...x, used: true } : x)));
    void send(button.id, button.title);
  };

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const text = draft.trim();
    if (!text || sending || signInNeeded) return;
    setDraft("");
    void send(text);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  };

  const empty = loaded && messages.length === 0;
  const lastUser = messages.map((m) => m.role).lastIndexOf("user");

  const renderMessage = (m: ChatMessage, pin: boolean) =>
    m.role === "user" ? (
      <div
        key={m.key}
        ref={pin ? pinRef : undefined}
        className="max-w-[80%] self-end whitespace-pre-wrap break-words rounded-xl bg-surface-subtle px-3.5 py-2.5 text-sm leading-[21px] text-ink"
      >
        {m.text}
      </div>
    ) : (
      <div key={m.key} className="group flex min-w-0 flex-col gap-3">
        <ChatMarkdown text={m.text} className={cn("answer text-ink", m.error && "text-danger-text")} />
        {!!m.buttons?.length && (
          <div className={cn("flex gap-2", m.buttons.some((b) => b.description) ? "max-w-[420px] flex-col" : "flex-wrap")}>
            {m.buttons.map((b) => (
              <button
                key={b.id}
                type="button"
                disabled={m.used || sending}
                onClick={() => tap(m, b)}
                className={cn(
                  "flex min-h-10 flex-col justify-center text-left text-[13.5px] font-medium text-ink disabled:cursor-default disabled:text-disabled-ink sm:min-h-8",
                  b.description
                    ? "items-start rounded-md border border-border-control bg-surface-card px-3.5 py-2 hover:bg-surface-subtle disabled:hover:bg-surface-card"
                    : "items-center rounded-pill bg-surface-subtle px-3.5 hover:bg-surface-sunk disabled:hover:bg-surface-subtle",
                )}
              >
                {b.title}
                {b.description && <span className="caption font-normal text-text-secondary">{b.description}</span>}
              </button>
            ))}
          </div>
        )}
        {m.expert && <ExpertMatch card={m.expert} />}
        {!m.error && <CopyButton text={m.text} />}
      </div>
    );
  const guest = !!me && !member;

  const composer = (
    <Composer
      draft={draft}
      setDraft={(text) => {
        setDraft(text);
        if (signInNeeded) writePending(text);
      }}
      onSubmit={submit}
      onKeyDown={onKeyDown}
      disabled={sending || signInNeeded}
      big={empty}
      placeholder={empty ? (guest ? "Explain your problem. The more you say, the better Wi helps." : "What do you need help with?") : "Reply to Wi"}
      hint={
        guest ? (
          signInNeeded ? (
            "Sign in with Google to send this."
          ) : (
            <>
              {me?.free_left} free {me?.free_left === 1 ? "message" : "messages"} · no sign-up
            </>
          )
        ) : empty ? (
          "Same Wi as on WhatsApp"
        ) : null
      }
    />
  );

  return (
    <div className="flex h-[calc(100dvh-52px)] min-h-0">
      <section aria-label="Conversation" className="relative flex min-w-0 flex-1 flex-col">
        {empty ? (
          <div className="flex flex-1 flex-col items-center gap-7 overflow-y-auto px-4 pb-12 pt-14 sm:pt-20">
            <div className="flex max-w-[640px] flex-col items-center gap-3.5 text-center">
              {guest ? (
                <>
                  <h1 className="hero m-0 text-ink">
                    Explain a problem.
                    <br />
                    Wi sorts it out.
                  </h1>
                  <p className="m-0 text-base leading-6 text-text-secondary">
                    Wi answers, plans the next steps, and when you need a person, finds an expert you can talk to.
                  </p>
                </>
              ) : (
                <h1 className="display m-0 text-ink">
                  {greeting()}
                  {name ? `, ${name.split(" ")[0]}` : ""}
                </h1>
              )}
            </div>
            <div className="flex w-full max-w-[640px] flex-col gap-3">
              {composer}
              <div className="flex flex-wrap justify-center gap-1.5">
                {(member ? SUGGESTIONS : GUEST_SUGGESTIONS).map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => void send(s)}
                    disabled={sending}
                    className="inline-flex h-10 items-center rounded-pill bg-surface-subtle px-3.5 text-[13px] font-medium text-ink hover:bg-surface-sunk sm:h-8"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
            {guest && (
              <ul className="m-0 flex list-none flex-wrap justify-center gap-x-6 gap-y-1 p-0 pt-4">
                {["Your data stays yours", "Wi asks before it books or pays", "Same Wi on WhatsApp"].map((t) => (
                  <li key={t} className="caption text-text-muted">
                    {t}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <>
            <div ref={scrollRef} className="flex-1 overflow-y-auto">
              <div className="mx-auto flex w-full max-w-[680px] flex-col gap-6 px-4 pb-6 pt-6 sm:px-6 sm:pt-8">
                {!loaded && (
                  <div className="flex justify-center py-20">
                    <Spinner size={22} className="text-text-muted" />
                  </div>
                )}

                {failed && (
                  <div className="caption flex items-center gap-3 rounded-md bg-warning-tint px-4 py-2 text-warning-ink" role="status">
                    <span className="flex-1">Your earlier messages didn&apos;t load.</span>
                    <button type="button" onClick={() => void load()} className={buttonSecondary}>
                      Try again
                    </button>
                  </div>
                )}

                {items.length > 0 && <WaitingStrip items={items} onTap={(b) => void send(b.id, b.title)} disabled={sending} />}

                {messages.slice(0, lastUser < 0 ? messages.length : lastUser).map((m) => renderMessage(m, false))}

                {lastUser >= 0 ? (
                  // Your latest turn: pinned near the top after you send, with room below for the answer.
                  <div className="flex flex-col gap-6" style={turnPinned && viewHeight ? { minHeight: viewHeight - 56 } : undefined}>
                    {messages.slice(lastUser).map((m, i) => renderMessage(m, i === 0))}
                    {signInNeeded && <SignInCard />}
                    {sending && <Thinking />}
                  </div>
                ) : (
                  <>
                    {signInNeeded && <SignInCard />}
                    {sending && <Thinking />}
                  </>
                )}
              </div>
            </div>

            {!atBottom && messages.length > 0 && (
              <button
                type="button"
                aria-label="Scroll to the latest message"
                onClick={() => toBottom()}
                className="absolute bottom-[104px] left-1/2 z-10 flex size-9 -translate-x-1/2 items-center justify-center rounded-pill border border-border-control bg-surface-card text-text-secondary shadow-card hover:text-ink"
              >
                <ArrowDownIcon size={16} />
              </button>
            )}

            <div className="shrink-0 bg-surface-card px-4 pb-4 pt-2 sm:px-6">
              <div className="mx-auto max-w-[680px]">{composer}</div>
              {member && (
                <p className="m-0 mx-auto mt-2 max-w-[680px] text-center text-xs text-text-muted">
                  Wi asks before it sends, books or pays for anything.
                </p>
              )}
            </div>
          </>
        )}
      </section>

      <aside
        aria-label="Waiting on you"
        className={cn(!member && "!hidden", "hidden w-[320px] shrink-0 overflow-y-auto border-l border-border-subtle bg-surface-page xl:block")}
      >
        <div className="flex flex-col gap-3 p-5">
          <div className="flex items-center gap-2">
            <h2 className="m-0 flex-1 text-[15px] font-semibold leading-[22px]">Waiting on you</h2>
            {items.length > 0 && <span className="tag inline-flex h-[22px] items-center rounded-pill bg-surface-sunk px-2 text-text-secondary">{items.length}</span>}
          </div>
          {items.length === 0 ? (
            <p className="caption m-0 text-text-muted">Nothing right now. Questions, drafts and reminders Wi needs you for show up here.</p>
          ) : (
            items.map((item) => <WaitingCard key={item.ref} item={item} disabled={sending} onTap={(b) => void send(b.id, b.title)} />)
          )}
          <p className="caption m-0 text-text-muted">Answer here, in the chat or on WhatsApp. It&apos;s the same list.</p>
        </div>
      </aside>
    </div>
  );
}

/** The message box: big and centred on a new chat, a slim bar under a conversation. */
function Composer({
  draft,
  setDraft,
  onSubmit,
  onKeyDown,
  disabled,
  big,
  placeholder,
  hint,
}: {
  draft: string;
  setDraft: (text: string) => void;
  onSubmit: (event?: FormEvent) => void;
  onKeyDown: (event: KeyboardEvent<HTMLTextAreaElement>) => void;
  disabled: boolean;
  big: boolean;
  placeholder: string;
  hint: React.ReactNode;
}) {
  return (
    <form
      onSubmit={onSubmit}
      className={cn(
        "flex flex-col gap-2 rounded-[20px] border border-border-control bg-surface-card focus-within:border-text-muted",
        big ? "px-4 pb-3 pt-3.5 shadow-card sm:pl-[18px]" : "py-2 pl-4 pr-2.5",
      )}
    >
      <label htmlFor="wi-message" className="sr-only">
        Message Wi
      </label>
      <div className="flex items-end gap-2">
        <textarea
          id="wi-message"
          rows={big ? 2 : 1}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={placeholder}
          maxLength={4000}
          className={cn(
            "max-h-48 flex-1 resize-none bg-transparent py-1.5 text-base leading-[22px] text-ink outline-none sm:text-[15px] [field-sizing:content] placeholder:text-text-muted",
            big ? "min-h-14" : "min-h-9",
          )}
        />
        {!big && <SendButton disabled={!draft.trim() || disabled} />}
      </div>
      {(big || hint) && (
        <div className="flex items-center gap-2">
          <span className="caption flex-1 text-text-muted">{hint}</span>
          {big && <SendButton disabled={!draft.trim() || disabled} />}
        </div>
      )}
    </form>
  );
}

function SendButton({ disabled }: { disabled: boolean }) {
  return (
    <button
      type="submit"
      aria-label="Send"
      disabled={disabled}
      className="flex size-[34px] shrink-0 items-center justify-center rounded-pill bg-brand-blue text-white hover:bg-brand-blue-hover disabled:bg-surface-sunk disabled:text-text-muted"
    >
      <ArrowUpIcon size={16} strokeWidth={2.4} />
    </button>
  );
}

/** After the free messages: sign in with Google to go on (the chat so far comes along). */
function SignInCard() {
  return (
    <div className="flex flex-col gap-3.5 rounded-xl border border-border-subtle bg-surface-card p-5">
      <h2 className="h3 m-0 text-[15px]">Save this chat and keep going</h2>
      <p className="caption m-0 text-text-secondary">
        You&apos;ve used your free messages. Sign in to keep going. It&apos;s free, and this chat comes with you.
      </p>
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
        {["Wi keeps everything you've told it", "Connect Gmail and Calendar only if you want", "Add WhatsApp later for reminders"].map((t) => (
          <li key={t} className="caption flex items-center gap-2 text-text-secondary">
            <CheckIcon size={14} className="text-success" />
            {t}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-3">
        <a
          href={GOOGLE_SIGN_IN}
          className="inline-flex h-11 items-center gap-2.5 rounded-pill border border-border-control bg-surface-card px-5 text-sm font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink"
        >
          <GoogleMark />
          Continue with Google
        </a>
        <span className="caption text-text-muted">Already on Wi? Same button.</span>
      </div>
    </div>
  );
}

function WaitingCard({ item, onTap, disabled }: { item: WiWaitingItem; onTap: (b: WiButton) => void; disabled: boolean }) {
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-border-subtle bg-surface-card p-3.5">
      <div className="flex items-center gap-2">
        <span className="g g-wait" aria-hidden="true" />
        <span className="text-sm font-semibold">{item.title}</span>
      </div>
      <div className="caption text-text-secondary">{item.text}</div>
      <div className="flex flex-wrap gap-2">
        {item.buttons.map((b, i) => (
          <button
            key={b.id}
            type="button"
            disabled={disabled}
            onClick={() => onTap(b)}
            className={cn(
              "h-10 rounded-md px-3 text-[13px] font-medium disabled:opacity-60 sm:h-8",
              i === 0
                ? "border border-brand-blue bg-brand-blue text-white hover:bg-brand-blue-hover"
                : "border border-border-control bg-surface-card text-ink hover:bg-surface-subtle",
            )}
          >
            {b.title}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Below the wide layout, the waiting list folds into one line above the chat. */
function WaitingStrip({ items, onTap, disabled }: { items: WiWaitingItem[]; onTap: (b: WiButton) => void; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="xl:hidden">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex min-h-11 w-full items-center gap-2.5 rounded-md border border-border-subtle bg-surface-page px-3 text-left text-sm font-medium text-ink"
      >
        <span className="g g-wait" aria-hidden="true" />
        <span className="flex-1">{items.length} waiting on you</span>
        <span className="caption text-text-muted">{open ? "Hide" : "Show"}</span>
      </button>
      {open && (
        <div className="mt-2 flex flex-col gap-2">
          {items.map((item) => (
            <WaitingCard key={item.ref} item={item} disabled={disabled} onTap={onTap} />
          ))}
        </div>
      )}
    </div>
  );
}

/** While Wi works on an answer: three soft dots, as in ChatGPT. */
function Thinking({ label = "Thinking" }: { label?: string }) {
  return (
    <div aria-live="polite" className="flex items-center gap-2 text-[13px] text-text-muted">
      <span className="thinking" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      {label}
    </div>
  );
}

/** Copy an answer: under every answer, quiet until you need it. */
function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      aria-label={copied ? "Copied" : "Copy"}
      title={copied ? "Copied" : "Copy"}
      onClick={() => {
        void navigator.clipboard?.writeText(text).then(() => {
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1500);
        });
      }}
      className="-ml-1.5 -mt-1.5 flex size-8 items-center justify-center rounded-md text-text-muted opacity-100 hover:bg-surface-subtle hover:text-ink sm:opacity-0 sm:group-hover:opacity-100 sm:focus-visible:opacity-100"
    >
      {copied ? <CheckIcon size={15} /> : <CopyIcon size={15} />}
    </button>
  );
}

/** The listed expert who fits this question, under Wi's answer (the mockup's "Best match"). */
function ExpertMatch({ card }: { card: ExpertCard }) {
  const href = card.chat_id ? expertChatHref(card.chat_id) : "/";
  return (
    <div className="flex max-w-[560px] flex-col gap-3 rounded-xl border border-border-subtle bg-surface-card px-4 pb-3.5 pt-4">
      <span className="text-xs font-semibold text-brand-blue">Best match</span>
      <div className="flex items-center gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-pill bg-surface-sunk text-sm font-semibold text-text-secondary">
          {card.initials}
        </span>
        <div className="flex min-w-0 flex-col">
          <span className="text-[15px] font-semibold leading-[22px]">{card.name}</span>
          {card.headline && <span className="truncate text-[13px] text-text-secondary">{card.headline}</span>}
        </div>
      </div>
      {card.reason && (
        <p className="m-0 text-[15px] leading-[22px]">
          <span className="text-text-muted">Why for you:</span> {card.reason}
        </p>
      )}
      {card.price && (
        <div className="flex items-center gap-1.5 text-[13px] text-text-secondary">
          <span className="font-medium text-ink">{card.price}</span>
          {card.duration_minutes && <span>{card.duration_minutes} min</span>}
        </div>
      )}
      <div className="flex gap-2 pt-0.5">
        <Link href={href} className="inline-flex h-10 items-center rounded-md border border-border-control bg-surface-card px-3.5 text-sm font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink sm:h-9">
          Chat free
        </Link>
        <Link href={`${href}&book=1`} className="inline-flex h-10 items-center rounded-pill bg-brand-blue px-4 text-sm font-medium text-white no-underline hover:bg-brand-blue-hover hover:text-white sm:h-9">
          Book a call
        </Link>
      </div>
    </div>
  );
}
