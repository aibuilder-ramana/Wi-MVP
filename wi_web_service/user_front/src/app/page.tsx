"use client";
// Chat with Wi on the website: one conversation, separate from WhatsApp's; what Wi
// knows about the person is shared by both (wi_web_service/api/chat.py).
// A message is answered by the same agent; Wi's buttons send their id back, so
// a tap here goes exactly to its item, as on WhatsApp. The history is read
// once when the chat opens, never on a timer.
import { PersonAvatar } from "@/components/wi/Account";
import Link from "next/link";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  ArrowDownIcon,
  ArrowUpIcon,
  BriefcaseIcon,
  CalculatorIcon,
  ChatMarkdown,
  CheckIcon,
  CopyIcon,
  GraduationCapIcon,
  MessageCircleIcon,
  ScaleIcon,
  ShieldIcon,
  SparkleIcon,
  Spinner,
  WiAvatar,
  cn,
} from "@/components/ui";
import { useChatScroll } from "@/components/wi/useChatScroll";
import { nextKey, useChatStore, type WiChatMessage } from "@/components/wi/ChatStore";
import { buttonPrimary, buttonSecondary } from "@/components/wi/parts";
import { useWaiting } from "@/components/wi/WaitingContext";
import { ApiError } from "@/lib/api/client";
import { getWiHistory, replayAfterConnect, sendToWi, type ChatMe, type ExpertCard, type WiButton } from "@/lib/api/wi";
import { BookingSheet, timeLabel } from "@/components/wi/BookingSheet";
import { SIGN_UP_BUTTON_ID, SignUpTerms, WhatsAppSignUp, openSignUp } from "@/components/wi/WhatsAppSignUp";
import { EXPERT_CHATS_CHANGED, expertChatHref } from "@/lib/api/experts";
import { isMember, useChatter } from "@/components/wi/ChatterContext";

const SUGGESTIONS = [
  { text: "What's on my calendar today?", icon: null },
  { text: "Anything important in my email?", icon: null },
  { text: "Remind me to call mom at 7 pm", icon: null },
  { text: "Find me an expert for my back pain", icon: null },
];
// Before signing in there's no Gmail or Calendar to ask about.
const GUEST_SUGGESTIONS = [
  { text: "What should my child major in?", icon: <GraduationCapIcon size={16} /> },
  { text: "Switching careers at 35", icon: <BriefcaseIcon size={16} /> },
  { text: "I'm an NRI selling property in India", icon: <CalculatorIcon size={16} /> },
  { text: "Property dispute in India", icon: <ScaleIcon size={16} /> },
  { text: "My acne keeps coming back", icon: <SparkleIcon size={16} /> },
];
const GUEST_PLACEHOLDER_HINTS = [
  "Ask about a health concern",
  "Understand a tax or legal issue",
  "Plan your education or career",
  "Find the right expert for your situation",
];
// A message typed before signing up waits here through the WhatsApp sign-up,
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

type ServerMessage = { role: "user" | "wi"; text: string; expert?: ExpertCard; no_expert?: string };

const squash = (text: string) => text.replace(/\s+/g, " ").trim();
const userCount = (xs: { role: string }[]) => xs.filter((x) => x.role === "user").length;
const lastUserIn = (xs: { role: string }[]) => xs.map((x) => x.role).lastIndexOf("user");

/** The server's messages, merged with what is on screen. The history keeps
 * only words, so until a new turn arrives the latest turn stays exactly as it
 * was shown: its buttons, its notes and a reply still appearing (live
 * 2026-12-15: they flashed and vanished on the next read). Older messages
 * keep their buttons, card and note where the words match. */
function mergeHistory(server: ServerMessage[], local: ChatMessage[]): ChatMessage[] {
  const localCut = lastUserIn(local);
  const serverCut = lastUserIn(server);
  const localReplies = local.slice(localCut + 1).filter((m) => m.role === "wi" && !m.error).length;
  const serverReplies = server.slice(serverCut + 1).length;
  const keepTurn = localCut >= 0 && userCount(server) === userCount(local) && serverReplies <= localReplies;
  const older = keepTurn ? server.slice(0, serverCut) : server;
  const kept = new Map<string, ChatMessage[]>();
  for (const m of keepTurn ? local.slice(0, localCut) : local) {
    const id = `${m.role}:${squash(m.text)}`;
    kept.set(id, [...(kept.get(id) ?? []), m]);
  }
  const merged = older.map((m): ChatMessage => {
    const same = kept.get(`${m.role}:${squash(m.text)}`)?.shift();   // each shown message is used once
    return { key: same?.key ?? nextKey(), role: m.role, text: m.text, buttons: same?.buttons, used: same?.used,
             expert: m.expert ?? same?.expert, noExpert: m.no_expert ?? same?.noExpert };
  });
  return keepTurn ? [...merged, ...local.slice(localCut)] : merged;
}

/** Only a page of this site ("/connect/google"), never another site or "//host". */
const isSitePath = (url?: string): url is string => !!url && url.startsWith("/") && !url.startsWith("//");

const reducedMotion = () =>
  typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** The chat with Wi on the website: one conversation (WhatsApp is a separate
 * one); what Wi knows about the person is shared by both. */
export default function WiChat() {
  const { refresh } = useWaiting();      // the menu's Waiting on you, refreshed after each turn
  // Kept by the app frame for the whole visit: back from an expert chat, the conversation is already here.
  // What this chat had when you left it (ChatStore): shown at once, then refreshed.
  const { wiChat, keepWiChat, refreshWebChat } = useChatStore();
  const cacheKey = "web";
  const cached = wiChat(cacheKey);
  const [messages, setMessages] = useState<ChatMessage[]>(cached?.messages ?? []);
  const [loaded, setLoaded] = useState(cached?.loaded ?? false);
  const messagesRef = useRef(messages);
  useEffect(() => {
    messagesRef.current = messages;
    keepWiChat(cacheKey, { messages, loaded });
  }, [cacheKey, messages, loaded, keepWiChat]);
  const [sending, setSending] = useState(false);
  const [draft, setDraft] = useState("");
  const [guestHint, setGuestHint] = useState(0);
  const [quickPromptSelected, setQuickPromptSelected] = useState(false);
  const { me, setFreeLeft } = useChatter();
  const name = isMember(me) ? me?.name ?? null : null;
  // Not signed up: 10 free messages (owner, 2026-12-16), then sending asks to sign up with WhatsApp.
  const signInNeeded = !!me && !isMember(me) && !me.free_left;
  const [askSignIn, setAskSignIn] = useState(false);
  const [failed, setFailed] = useState(false);   // the earlier messages couldn't be read
  const { scrollRef, pinRef, atBottom, viewHeight, toBottom, pinOnNextRender, afterMessages, followIfAtBottom, restore } = useChatScroll();
  // Set by your first message in this visit: from then on your latest turn is at least one screen tall.
  const [turnPinned, setTurnPinned] = useState(false);
  const sendingRef = useRef(false);

  const member = isMember(me);

  const load = useCallback(async () => {
    if (sendingRef.current) return;     // the reply on its way would be overwritten
    try {
      const server = await getWiHistory();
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
  }, [followIfAtBottom]);

  // Read once when the chat opens, never again on a timer (owner, 2026-12-15:
  // refreshing the chat is bad behaviour). Back from another page in the same
  // visit, the chat as you left it is shown and not read again.
  const readOnOpen = useRef(!cached?.loaded);
  useEffect(() => {
    if (!readOnOpen.current) return;
    readOnOpen.current = false;
    const first = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(first);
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
      if (signInNeeded) {
        setDraft(shown);           // kept through sign-in (this tab)
        writePending(shown);
        setAskSignIn(true);
        return;
      }
      sendingRef.current = true;
      setSending(true);
      pinOnNextRender();
      setTurnPinned(true);
      setMessages((m) => [...m, { key: nextKey(), role: "user", text: shown }]);
      try {
        const reply = await sendToWi(text);
        const next = [...messagesRef.current, ...reply.messages.map((r) => ({
          key: nextKey(), role: "wi" as const, text: r.text, buttons: r.buttons, expert: r.expert, noExpert: r.no_expert,
          // A clarification is one interactive form. Revealing its raw text
          // first made the choices appear to load later, even though the API
          // returned both together.
          reveal: !reducedMotion() && !parseQuestions(r.text),
        }))];
        setMessages(next);
        // A recommendation opens a chat with that expert: the menu's Experts shows it now.
        if (reply.messages.some((r) => r.expert?.chat_id)) window.dispatchEvent(new Event(EXPERT_CHATS_CHANGED));
        if (typeof reply.free_left === "number") setFreeLeft(reply.free_left);
      } catch (error) {
        if (error instanceof ApiError && error.code === "sign_in_required") {
          setMessages((m) => m.slice(0, -1));   // not sent: it stays in the box below
          setDraft(shown);
          writePending(shown);
          setFreeLeft(0);
          setAskSignIn(true);
          return;
        }
        const text = error instanceof ApiError ? error.message : "Wi couldn't answer just now. Please try again in a moment.";
        setMessages((m) => [...m, { key: nextKey(), role: "wi", text, error: true }]);
      } finally {
        sendingRef.current = false;
        setSending(false);
        void refresh();
        refreshWebChat();          // the first message names the chat (the menu shows it)
      }
    },
    [refresh, setFreeLeft, pinOnNextRender, refreshWebChat, signInNeeded],
  );

  // Back from connecting Google (/?connected=google): the request that was
  // waiting for it ("send an email to ...") runs again here, once the chat
  // has been read (owner, 2026-12-16: it only ran again on WhatsApp).
  const replayed = useRef(false);
  useEffect(() => {
    if (!member || !loaded || replayed.current) return;
    const url = new URL(window.location.href);
    if (url.searchParams.get("connected") !== "google") return;
    replayed.current = true;
    url.searchParams.delete("connected");
    window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    sendingRef.current = true;
    queueMicrotask(() => {
      setSending(true);
      pinOnNextRender();
      replayAfterConnect()
        .then((reply) => {
          if (!reply.replayed || !reply.messages.length) return;
          setMessages((m) => [
            ...m,
            { key: nextKey(), role: "user" as const, text: reply.question ?? "" },
            ...reply.messages.map((r) => ({ key: nextKey(), role: "wi" as const, text: r.text, buttons: r.buttons,
                                            expert: r.expert, noExpert: r.no_expert,
                                            reveal: !reducedMotion() && !parseQuestions(r.text) })),
          ].filter((x) => x.text));
        })
        .catch(() => {})
        .finally(() => {
          sendingRef.current = false;
          setSending(false);
          void refresh();
        });
    });
  }, [member, loaded, pinOnNextRender, refresh]);

  // Signed up after the free messages: the message that was waiting is sent
  // on its own (owner, 2026-12-16), once the chat (with the free messages in
  // it) has been read, so it lands after them. Once per visit.
  const sentPending = useRef(false);
  useEffect(() => {
    if (!member || !loaded || sentPending.current) return;
    const pending = readPending();
    if (!pending) return;
    sentPending.current = true;
    writePending("");
    queueMicrotask(() => void send(pending));
  }, [member, loaded, send]);

  const tap = (message: ChatMessage, button: WiButton) => {
    if (sendingRef.current) return;
    setMessages((m) => m.map((x) => (x.key === message.key ? { ...x, used: true } : x)));
    void send(button.id, button.title);
  };

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const text = draft.trim();
    if (!text || sending) return;
    setQuickPromptSelected(false);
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
  // Only the latest of Wi's messages takes answers to its questions.
  const lastWiKey = [...messages].reverse().find((x) => x.role === "wi")?.key;
  const lastUser = messages.map((m) => m.role).lastIndexOf("user");

  const revealed = useCallback((key: string) => {
    setMessages((ms) => ms.map((x) => (x.key === key && x.reveal ? { ...x, reveal: false } : x)));
  }, []);
  // Several messages in one reply appear one after the other.
  const firstRevealing = messages.findIndex((m) => m.reveal);

  // Each message with who said it: Wi's logo on the left, the person's photo
  // (or a generated avatar) on the right (owner, 2026-12-16).
  const renderMessage = (m: ChatMessage, pin: boolean) => {
    const body = renderBody(m, pin);
    if (!body) return null;
    return m.role === "user" ? (
      <div key={m.key} className="flex items-start justify-end gap-2.5">
        {body}
        <UserAvatar me={me} />
      </div>
    ) : (
      <div key={m.key} className="flex items-start gap-3">
        <WiAvatar size={24} className="mt-0.5" />
        <div className="flex min-w-0 flex-1 flex-col">{body}</div>
      </div>
    );
  };

  /** What the user asked before this answer: their message, with their answers to Wi's
   *  clarifying questions (the note the booking sheet starts from). */
  const questionBefore = (key: string): string => {
    const at = messages.findIndex((x) => x.key === key);
    const asked: string[] = [];
    for (let i = at - 1; i >= 0; i--) {
      const x = messages[i];
      if (x.role === "user") asked.unshift(x.text);
      else if (!parseQuestions(x.text)) break;
    }
    return asked.join("\n").trim();
  };

  const renderBody = (m: ChatMessage, pin: boolean) =>
    m.reveal && messages[firstRevealing]?.key !== m.key ? null : m.reveal ? (
      <div key={m.key} className="group flex min-w-0 flex-col gap-3">
        <Reveal text={m.text} onDone={() => revealed(m.key)} />
      </div>
    ) : m.role === "user" ? (
      <div
        key={m.key}
        ref={pin ? pinRef : undefined}
        className="max-w-[80%] self-end whitespace-pre-wrap break-words rounded-xl bg-surface-subtle px-3.5 py-2.5 text-sm leading-[21px] text-ink"
      >
        {m.text}
      </div>
    ) : (
      <div key={m.key} className="group flex min-w-0 flex-col gap-3">
        {(() => {
          const questions = parseQuestions(m.text);
          const skip = questions ? m.buttons?.find(isClarifySkipButton) : undefined;
          return questions ? (
            <ClarifyForm questions={questions} disabled={!!m.used || sending || m.key !== lastWiKey}
                         onSubmit={(text) => {
                           setMessages((ms) => ms.map((x) => (x.key === m.key ? { ...x, used: true } : x)));
                           void send(text);
                         }}
                         onSkip={skip ? () => tap(m, skip) : undefined} />
          ) : (
            <ChatMarkdown text={m.text} className={cn("answer text-ink", m.error && "text-danger-text")} />
          );
        })()}
        {!!m.buttons?.length && (
          <div className={cn("flex gap-2", m.buttons.some((b) => b.description) ? "max-w-[420px] flex-col" : "flex-wrap")}>
            {m.buttons.filter((b) => !parseQuestions(m.text) || (!isOptionButton(b) && !isClarifySkipButton(b))).map((b) => b.id === SIGN_UP_BUTTON_ID ? (
              <button key={b.id} type="button" onClick={openSignUp} className={cn(buttonPrimary, "min-h-10 self-start sm:min-h-8")}>
                {b.title}
              </button>
            ) : isSitePath(b.url) ? (
              <a key={b.id} href={b.url} className={cn(buttonPrimary, "min-h-10 self-start sm:min-h-8")}>
                {b.title}
              </a>
            ) : (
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
        {m.expert && <ExpertMatch card={m.expert} member={member} question={questionBefore(m.key)} />}
        {m.noExpert && !m.expert && (
          <p className="caption m-0 max-w-[560px] rounded-xl border border-border-subtle bg-surface-card px-4 py-3 text-text-secondary">
            {m.noExpert}
          </p>
        )}
        {!m.error && <CopyButton text={m.text} />}
      </div>
    );
  const guest = !!me && !member;
  useEffect(() => {
    if (!guest || !empty || draft) return;
    const timer = window.setInterval(() => setGuestHint((hint) => (hint + 1) % GUEST_PLACEHOLDER_HINTS.length), 4000);
    return () => window.clearInterval(timer);
  }, [draft, empty, guest]);

  const composer = (
    <Composer
      draft={draft}
      setDraft={(text) => {
        setQuickPromptSelected(false);
        setDraft(text);
        if (signInNeeded) writePending(text);
      }}
      onSubmit={submit}
      onKeyDown={onKeyDown}
      disabled={sending}
      big={empty}
      placeholder={quickPromptSelected ? "" : empty ? (guest ? GUEST_PLACEHOLDER_HINTS[guestHint] : "What do you need help with?") : "Reply to Wi"}
      hint={quickPromptSelected ? null : (
        guest ? (
          signInNeeded ? (
            "Sign up to keep chatting with Wi"
          ) : (
            <>
              Try Wi for free · No sign-up required
            </>
          )
        ) : empty ? (
          "Same Wi as on WhatsApp"
        ) : null
      )}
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
                    Big decisions.
                    <br />
                    Better answers. Real experts.
                  </h1>
                  <p className="m-0 text-base leading-6 text-text-secondary">
                    Get in-depth answers, practical guidance and connect with the right people — from your own network to trusted experts.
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
              {askSignIn && <SignInCard />}
              <div className="flex flex-wrap justify-center gap-1.5">
                {(member ? SUGGESTIONS : GUEST_SUGGESTIONS).map(({ text, icon }) => (
                  <button
                    key={text}
                    type="button"
                    onClick={() => {
                      setQuickPromptSelected(true);
                      setDraft("");
                      writePending("");
                      void send(text);
                    }}
                    disabled={sending}
                    className={cn("inline-flex h-10 items-center rounded-pill bg-surface-subtle px-3.5 text-[13px] font-medium text-ink hover:bg-surface-sunk sm:h-8", icon && "gap-2")}
                  >
                    {icon && <span className="text-text-muted">{icon}</span>}
                    {text}
                  </button>
                ))}
              </div>
            </div>
            {guest && (
              <ul className="m-0 flex list-none flex-wrap justify-center gap-x-6 gap-y-1 p-0 pt-4">
                {[
                  { text: "Privacy in your control", icon: <ShieldIcon size={14} /> },
                  { text: "Verified human experts", icon: <CheckIcon size={14} /> },
                  { text: "Available on WhatsApp", icon: <MessageCircleIcon size={14} /> },
                ].map(({ text, icon }) => (
                  <li key={text} className="caption inline-flex items-center gap-1.5 text-text-muted">
                    {icon}{text}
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


                {messages.slice(0, lastUser < 0 ? messages.length : lastUser).map((m) => renderMessage(m, false))}

                {lastUser >= 0 ? (
                  // Your latest turn: pinned near the top after you send, with room below for the answer.
                  <div className="flex flex-col gap-6" style={turnPinned && viewHeight ? { minHeight: viewHeight - 56 } : undefined}>
                    {messages.slice(lastUser).map((m, i) => renderMessage(m, i === 0))}
                    {askSignIn && <SignInCard />}
                    {sending && <Thinking />}
                  </div>
                ) : (
                  <>
                    {askSignIn && <SignInCard />}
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

/** Out of free messages (or straight away when there are none): sign up with WhatsApp here; the message waits in the box. */
function SignInCard() {
  return (
    <div className="flex w-full max-w-[440px] flex-col gap-4 self-center rounded-2xl border border-border-subtle bg-surface-card px-6 pb-5 pt-6 shadow-card">
      <div className="flex flex-col gap-1">
        <h2 className="m-0 text-[17px] font-semibold leading-6 text-ink">Continue with WhatsApp</h2>
        <p className="m-0 text-[13.5px] leading-5 text-text-secondary">
          Sign up or sign in to keep chatting. It&apos;s free, and your conversation so far is kept.
        </p>
      </div>
      <WhatsAppSignUp />
      <SignUpTerms />
    </div>
  );
}


/** A non-interactive reply appearing letter by letter, as in ChatGPT: about
 * 2-4 seconds whatever its length. Interactive clarification forms bypass
 * this so their questions and controls appear atomically. */
function Reveal({ text, onDone }: { text: string; onDone: () => void }) {
  const [shown, setShown] = useState(0);
  const done = useRef(onDone);
  useEffect(() => {
    done.current = onDone;
  }, [onDone]);
  useEffect(() => {
    if (shown >= text.length) {
      done.current();
      return;
    }
    const step = Math.max(2, Math.ceil(text.length / 240));
    const frame = window.requestAnimationFrame(() => setShown((n) => Math.min(text.length, n + step)));
    return () => window.cancelAnimationFrame(frame);
  }, [shown, text]);
  return <ChatMarkdown text={text.slice(0, shown)} className="answer text-ink" />;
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

/** The listed expert who fits this question, under Wi's answer (the mockup's "Best match").
 *  Book a call opens the booking sheet over the chat (owner, 2026-12-19); Chat opens
 *  the chat with the expert. */
function ExpertMatch({ card, member, question }: { card: ExpertCard; member: boolean; question: string }) {
  const href = card.chat_id ? expertChatHref(card.chat_id) : "/";
  const [booking, setBooking] = useState(false);
  // Booked from this card: kept with the card, so a reload still shows it.
  const [booked, setBooked] = useState<{ chatId: string; label: string } | null>(
    card.booked_starts_at && card.chat_id ? { chatId: card.chat_id, label: timeLabel(card.booked_starts_at) } : null);
  // A visitor signs up first (WhatsApp); the card and its chat stay with them.
  const ask = member ? undefined : (event: React.MouseEvent) => { event.preventDefault(); openSignUp(); };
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
      {card.price && !booked && (
        <div className="flex items-center gap-1.5 text-[13px] text-text-secondary">
          <span className="font-medium text-ink">{card.price}</span>
          {card.duration_minutes && <span>{card.duration_minutes} min</span>}
        </div>
      )}
      {booked ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pt-0.5">
          <span className="inline-flex items-center gap-1.5 text-[14px] font-medium text-success">
            <CheckIcon size={15} />Booked {booked.label}
          </span>
          <Link href={expertChatHref(booked.chatId)} className="text-sm font-medium text-brand-blue">Message {card.first_name}</Link>
        </div>
      ) : (
        <div className="flex gap-2 pt-0.5">
          {/* Same app: client navigation, no reload (owner, 2026-12-17). */}
          <Link href={href} onClick={ask} className="inline-flex h-10 items-center rounded-md border border-border-control bg-surface-card px-3.5 text-sm font-medium text-ink no-underline hover:bg-surface-subtle hover:text-ink sm:h-9">
            Chat
          </Link>
          {/* No prices means nothing to book: Chat only. */}
          {card.price && <button type="button" onClick={member ? () => setBooking(true) : openSignUp}
                  className="inline-flex h-10 items-center rounded-pill bg-brand-blue px-4 text-sm font-medium text-white hover:bg-brand-blue-hover sm:h-9">
            Book a call
          </button>}
        </div>
      )}
      {booking && (
        <BookingSheet expertId={card.expert_id} suggestionId={card.suggestion_id ?? null} firstName={card.first_name}
                      headline={card.headline} question={question}
                      fallbackHref={card.chat_id ? `${href}&book=1` : href}
                      onBooked={(done, label) => setBooked({ chatId: done.chat_id, label })}
                      onClose={() => setBooking(false)} />
      )}
    </div>
  );
}


// --- Clarifying questions as choices (owner, 2026-12-16) ----------------------------
// Wi's questions arrive as text (wi_super_root agent/clarify/question.py:
// QUESTIONS_INTRO, then "N. question (option / option)" lines). Read from the
// text, the choices also come back with the history after a reload.
const QUESTIONS_INTRO = "To get this right for you, a few quick questions:";

type Question = { ask: string; options: string[] };

function parseQuestions(text: string): Question[] | null {
  const lines = text.split("\n").map((l) => l.trim());
  if (lines[0] !== QUESTIONS_INTRO) return null;
  const questions: Question[] = [];
  for (const line of lines.slice(1)) {
    if (!line) break;
    const body = line.replace(/^\d+\.\s*/, "");
    const match = body.match(/^(.*?)\s*\(([^()]*)\)\s*$/);
    questions.push(match ? { ask: match[1], options: match[2].split(" / ").map((o) => o.trim()).filter(Boolean) }
                         : { ask: body, options: [] });
  }
  return questions.length ? questions : null;
}

/** A likely-answer button (the open item's option buttons): the form's chips stand in for them. */
const isOptionButton = (b: WiButton) => /^oi:[^:]+:o[a-c]$/.test(b.id);
const isClarifySkipButton = (b: WiButton) => /^oi:[^:]+:s$/.test(b.id) && b.title === "Just suggest";

function ClarifyForm({ questions, disabled, onSubmit, onSkip }: {
  questions: Question[]; disabled: boolean; onSubmit: (text: string) => void; onSkip?: () => void;
}) {
  const [picked, setPicked] = useState<string[]>(() => questions.map(() => ""));
  const [other, setOther] = useState<string[]>(() => questions.map(() => ""));
  const answer = (i: number) => (other[i].trim() || picked[i]).trim();
  const ready = questions.some((_, i) => answer(i));
  const submit = () => {
    const parts = questions.map((q, i) => [q, answer(i)] as const).filter(([, a]) => a);
    if (!parts.length) return;
    onSubmit(questions.length === 1 ? parts[0][1]
      : parts.map(([q, a]) => `${questions.indexOf(q) + 1}. ${a}`).join("\n"));
  };
  return (
    <div className="flex max-w-[560px] flex-col gap-4">
      <div className="flex flex-col gap-1">
        <p className="m-0 text-[15px] leading-6 text-ink">A few quick questions will help me tailor the answer.</p>
        <p className="caption m-0 text-text-muted">Answer whatever you can.</p>
      </div>
      {questions.map((q, i) => (
        <fieldset key={q.ask} disabled={disabled} className="m-0 flex flex-col gap-2 border-0 p-0">
          <legend className="mb-2 p-0 text-[15px] font-medium leading-6 text-ink">
            {questions.length > 1 ? `${i + 1}. ` : ""}{q.ask}
          </legend>
          <div className="flex flex-wrap gap-2">
            {q.options.map((o) => {
              const on = picked[i] === o && !other[i].trim();
              return (
                <button key={o} type="button" aria-pressed={on}
                        onClick={() => { setPicked((p) => p.map((x, j) => (j === i ? (on ? "" : o) : x))); setOther((p) => p.map((x, j) => (j === i ? "" : x))); }}
                        className={cn("min-h-9 rounded-pill border px-3.5 text-[13.5px] font-medium transition-colors disabled:opacity-60",
                                      on ? "border-ink bg-ink text-surface-card" : "border-border-control bg-surface-card text-ink hover:bg-surface-subtle")}>
                  {o}
                </button>
              );
            })}
            <input aria-label={`Other answer: ${q.ask}`} value={other[i]} placeholder={q.options.length ? "Other…" : "Your answer"}
                   onChange={(e) => setOther((p) => p.map((x, j) => (j === i ? e.target.value : x)))}
                   onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); submit(); } }}
                   className="min-h-9 min-w-[120px] flex-1 rounded-pill border border-border-control bg-surface-card px-3.5 text-[13.5px] text-ink outline-none focus:border-ink" />
          </div>
        </fieldset>
      ))}
      {!disabled && (
        <div className="flex flex-wrap items-center gap-2">
          {onSkip && (
            <button type="button" onClick={onSkip} className={cn(buttonSecondary, "min-h-9 self-start")}>
              Just suggest
            </button>
          )}
          <button type="button" disabled={!ready} onClick={submit} className={cn(buttonPrimary, "min-h-9 self-start")}>
            Continue
          </button>
          <span className="caption basis-full text-text-muted">Skip any question you like — Wi will make a reasonable assumption.</span>
        </div>
      )}
    </div>
  );
}

/** The person beside their messages: the same avatar as the menu's account chip (Account.tsx). */
function UserAvatar({ me }: { me: ChatMe | null }) {
  return <PersonAvatar person={me} size={28} className="mt-0.5" />;
}
