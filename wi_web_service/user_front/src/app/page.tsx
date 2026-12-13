"use client";
// Chat with Wi: the same conversation as WhatsApp (wi_web_service/api/chat.py).
// A message is answered by the same agent; Wi's buttons send their id back, so
// a tap here goes exactly to its item, as on WhatsApp. Messages sent on
// WhatsApp show up here too (read again every POLL_MS while the tab is open).
import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ArrowUpIcon, ChatMarkdown, ClockIcon, Logo, Spinner, cn } from "@/components/ui";
import { buttonPrimary, buttonSecondary } from "@/components/wi/parts";
import { useWaiting } from "@/components/wi/WaitingContext";
import { ApiError } from "@/lib/api/client";
import { GOOGLE_SIGN_IN, getWiHistory, sendToWi, type WiButton, type WiWaitingItem } from "@/lib/api/wi";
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
  "Plan a healthy week of dinners",
  "Help me prepare for a job interview",
  "What should I see in Jaipur in 2 days?",
  "Find me an expert for my back pain",
];

type ChatMessage = { key: string; role: "user" | "wi"; text: string; buttons?: WiButton[]; used?: boolean; error?: boolean };

let counter = 0;
const nextKey = () => `m${++counter}`;

function greeting(): string {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

/** The server's messages, keeping the buttons (and whether they were used) of messages already on screen. */
function mergeHistory(server: { role: "user" | "wi"; text: string }[], local: ChatMessage[]): ChatMessage[] {
  const kept = new Map(local.filter((m) => m.buttons?.length).map((m) => [`${m.role}:${m.text}`, m]));
  return server.map((m) => {
    const same = kept.get(`${m.role}:${m.text}`);
    return { key: same?.key ?? nextKey(), role: m.role, text: m.text, buttons: same?.buttons, used: same?.used };
  });
}

export default function WiChat() {
  const { items, refresh } = useWaiting();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [sending, setSending] = useState(false);
  const [draft, setDraft] = useState("");
  const { me, setFreeLeft } = useChatter();
  const name = isMember(me) ? me?.name ?? null : null;
  // A guest (or a visitor) who used the free messages: sign in to go on.
  const signInNeeded = !!me && !isMember(me) && me.free_left === 0;
  const [failed, setFailed] = useState(false);   // the earlier messages couldn't be read
  const endRef = useRef<HTMLDivElement>(null);
  const sendingRef = useRef(false);

  const load = useCallback(async () => {
    if (sendingRef.current) return;     // the reply on its way would be overwritten
    try {
      const server = await getWiHistory();
      if (!sendingRef.current) setMessages((local) => mergeHistory(server, local));
      setFailed(false);
    } catch {
      setFailed(true);
    } finally {
      setLoaded(true);
    }
  }, []);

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

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [messages, sending]);

  const send = useCallback(
    async (text: string, shown: string = text) => {
      if (sendingRef.current || !text.trim()) return;
      sendingRef.current = true;
      setSending(true);
      setMessages((m) => [...m, { key: nextKey(), role: "user", text: shown }]);
      try {
        const reply = await sendToWi(text);
        setMessages((m) => [...m, ...reply.messages.map((r) => ({ key: nextKey(), role: "wi" as const, text: r.text, buttons: r.buttons }))]);
        if (typeof reply.free_left === "number") setFreeLeft(reply.free_left);
      } catch (error) {
        if (error instanceof ApiError && error.code === "sign_in_required") {
          setMessages((m) => m.slice(0, -1));   // not sent: it stays in the box below
          setDraft(shown);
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
    [refresh, setFreeLeft],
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

  return (
    <div className="flex min-h-0 flex-1">
      <section aria-label="Conversation" className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto flex w-full max-w-[760px] flex-col gap-5 px-4 py-6 sm:px-6">
            {!loaded && (
              <div className="flex justify-center py-20">
                <Spinner size={24} className="text-brand-blue" />
              </div>
            )}

            {empty && (
              <div className="flex items-start gap-3">
                <Logo size={28} alt="Wi" className="mt-0.5 shrink-0" />
                <div className="flex min-w-0 flex-1 flex-col gap-3">
                  <p className="body m-0 text-ink">
                    {greeting()}
                    {name ? `, ${name.split(" ")[0]}` : ""}! Ask me anything, or hand me something to take care of.
                  </p>
                  <div className="flex flex-wrap gap-2">
                    {(isMember(me) ? SUGGESTIONS : GUEST_SUGGESTIONS).map((s) => (
                      <button
                        key={s}
                        type="button"
                        onClick={() => void send(s)}
                        className="min-h-touch rounded-pill border border-border-control bg-surface-card px-4 text-sm text-ink hover:border-brand-blue"
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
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

            {messages.map((m) =>
              m.role === "user" ? (
                <div
                  key={m.key}
                  className="max-w-[78%] self-end whitespace-pre-wrap break-words rounded-[18px] rounded-br-md bg-brand-blue px-4 py-2.5 text-[15px] leading-snug text-white"
                >
                  {m.text}
                </div>
              ) : (
                <div key={m.key} className="flex items-start gap-3">
                  <Logo size={28} alt="Wi" className="mt-0.5 shrink-0" />
                  <div className="flex min-w-0 flex-1 flex-col gap-2.5">
                    <ChatMarkdown text={m.text} className={cn("body text-ink", m.error && "text-danger-text")} />
                    {!!m.buttons?.length && (
                      <div className={cn("flex gap-2", m.buttons.length > 3 ? "max-w-[420px] flex-col" : "flex-wrap")}>
                        {m.buttons.map((b) => (
                          <button
                            key={b.id}
                            type="button"
                            disabled={m.used || sending}
                            onClick={() => tap(m, b)}
                            className="flex min-h-touch flex-col items-start justify-center rounded-md border border-border-control bg-surface-card px-4 py-2 text-left text-[15px] font-semibold text-brand-blue hover:border-brand-blue disabled:cursor-default disabled:text-disabled-ink disabled:hover:border-border-control"
                          >
                            {b.title}
                            {b.description && <span className="caption font-normal text-text-secondary">{b.description}</span>}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ),
            )}

            {signInNeeded && <SignInCard />}

            {sending && (
              <div className="flex items-center gap-3" aria-live="polite">
                <Logo size={28} alt="" className="shrink-0" />
                <span className="caption flex items-center gap-2 text-text-muted">
                  <Spinner size={14} /> Wi is working on it…
                </span>
              </div>
            )}
            <div ref={endRef} />
          </div>
        </div>

        <div className="sticky bottom-0 bg-surface-page px-4 pb-4 pt-2 sm:px-6">
          <form
            onSubmit={submit}
            className="mx-auto flex max-w-[760px] items-end gap-2 rounded-[18px] border border-border-control bg-surface-card py-2 pl-4 pr-2 shadow-footer focus-within:border-brand-blue"
          >
            <label htmlFor="wi-message" className="sr-only">
              Message Wi
            </label>
            <textarea
              id="wi-message"
              rows={1}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Message Wi…"
              maxLength={4000}
              className="max-h-48 min-h-10 flex-1 resize-none bg-transparent py-2 text-base text-ink outline-none [field-sizing:content] placeholder:text-text-muted"
            />
            <button
              type="submit"
              aria-label="Send"
              disabled={!draft.trim() || sending || signInNeeded}
              className="flex size-10 shrink-0 items-center justify-center rounded-md bg-brand-blue text-white disabled:bg-disabled-fill disabled:text-disabled-ink"
            >
              <ArrowUpIcon size={18} />
            </button>
          </form>
          <p className="caption mx-auto mt-2 max-w-[760px] text-center text-text-muted">
            {me && !isMember(me) ? (
              signInNeeded ? (
                "Sign in with Google to keep chatting."
              ) : (
                <>
                  {me.free_left} free {me.free_left === 1 ? "message" : "messages"} left ·{" "}
                  <a href={GOOGLE_SIGN_IN} className="font-semibold text-brand-blue">
                    Sign in with Google
                  </a>
                </>
              )
            ) : (
              "Same chat as your WhatsApp. Wi asks before it sends, books or pays for anything."
            )}
          </p>
        </div>
      </section>

      <aside aria-label="Waiting on you" className={cn(!isMember(me) && "!hidden", "hidden w-[300px] shrink-0 border-l border-border-subtle bg-surface-card xl:block")}>
        <div className="sticky top-0 flex max-h-dvh flex-col gap-3 overflow-y-auto p-5">
          <div className="flex items-center justify-between">
            <h2 className="m-0 text-base font-semibold">Waiting on you</h2>
            {items.length > 0 && <span className="tag rounded-pill bg-tint-blue px-2.5 py-1 text-text-chip">{items.length}</span>}
          </div>
          {items.length === 0 ? (
            <p className="caption m-0 text-text-muted">Nothing right now. Questions, drafts and reminders Wi needs you for show up here.</p>
          ) : (
            items.map((item) => <WaitingCard key={item.ref} item={item} disabled={sending} onTap={(b) => void send(b.id, b.title)} />)
          )}
          <p className="caption m-0 text-text-muted">Answer here, in the chat or on WhatsApp - it&apos;s the same list.</p>
        </div>
      </aside>
    </div>
  );
}

/** After the free messages: sign in with Google to go on (the chat so far comes along). */
function SignInCard() {
  return (
    <div className="flex items-start gap-3">
      <Logo size={28} alt="Wi" className="mt-0.5 shrink-0" />
      <div className="flex min-w-0 flex-1 flex-col gap-3 rounded-xl border border-border-info bg-tint-blue-soft p-4">
        <p className="body m-0 text-ink">
          You&apos;ve used your free messages. Sign in with Google to keep going - this chat comes with you, and you can connect
          your Gmail and Calendar and add WhatsApp for reminders.
        </p>
        <a href={GOOGLE_SIGN_IN} className={`${buttonPrimary} self-start`}>
          Sign in with Google
        </a>
      </div>
    </div>
  );
}

function WaitingCard({ item, onTap, disabled }: { item: WiWaitingItem; onTap: (b: WiButton) => void; disabled: boolean }) {
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-border-subtle p-3.5">
      <div className="text-[15px] font-semibold">{item.title}</div>
      <div className="caption text-text-secondary">{item.text}</div>
      <div className="flex gap-2">
        {item.buttons.map((b, i) => (
          <button
            key={b.id}
            type="button"
            disabled={disabled}
            onClick={() => onTap(b)}
            className={cn(
              "h-9 rounded-[10px] px-3 text-sm font-semibold disabled:opacity-60",
              i === 0 ? "bg-brand-blue text-white" : "border border-border-control bg-surface-card text-ink",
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
        className="flex min-h-touch w-full items-center gap-2 rounded-md border border-border-info bg-tint-blue-soft px-3 text-left text-sm font-semibold text-ink-strong-blue"
      >
        <ClockIcon size={18} />
        <span className="flex-1">
          {items.length} waiting on you
        </span>
        <span className="caption font-normal">{open ? "Hide" : "Show"}</span>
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
