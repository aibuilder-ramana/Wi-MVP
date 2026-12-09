// design-system/components/ChatBubble/README.md
// Chat messages. Mine: a soft blue tint, on the right. Theirs: white with a border,
// on the left. Who is talking:
//  - default: (legacy) sender line OUTSIDE the bubble, above it: small avatar,
//    label and an "AI" tag (the onboarding AI twin preview).
//  - "twin": name + "AI twin" tag, above the bubble (the expert's view).
//  - "expert-ai": the user's view of the twin (D23): the expert's name above the
//    bubble, no tag, and a small SparkleIcon next to the time.
//  - "expert-human": the expert's name above the bubble, no AI marks.
//  - "wi": Wi itself (logo + "Wi" above the bubble): what the app does, such as
//    coordinating a booking. Never the twin, so it carries no "AI twin" tag.
// AI is labelled: to the expert, every twin message carries the "AI twin" tag;
// to the user, a small icon next to the time (D23).
import type { ReactNode } from "react";
import { Avatar } from "./Avatar";
import { Logo } from "./Logo";
import { SparkleIcon } from "./icons";
import { cn } from "./cn";
import { Ticks, type TickStatus } from "./Ticks";
import { TypingIndicator } from "./TypingIndicator";

type ChatBubbleProps = {
  /** "me" = my side (right, blue tint); "them" = the other side (left, white). */
  from: "me" | "them";
  children?: ReactNode;
  /** Who is talking, shown above the bubble. Theirs only in the default variant. */
  sender?: { name: string; label?: string; ai?: boolean };
  /** "twin", "expert-ai" and "expert-human" need `sender.name`; "wi" needs no sender. */
  variant?: "default" | "twin" | "expert-ai" | "expert-human" | "wi";
  /** A small action menu at the end of the sender line (the twin bubble in the expert's view). */
  menu?: ReactNode;
  /** Time inside the bubble, bottom right ("4:32 PM"). */
  time?: string;
  /** Delivery ticks next to the time (only on my messages). */
  ticks?: TickStatus;
  /** The twin is writing: a spinner replaces the text. */
  thinking?: boolean;
  /** Inside the bubble under the text: "Book a consultation", time slots. */
  footer?: ReactNode;
  /** A line under the text in `warning-ink`: "Not sent. Tap to retry". */
  error?: string;
  /** Mine only: makes the bubble a button (a question to tap, or "Tap to retry"). */
  onClick?: () => void;
  disabled?: boolean;
};

const colors = {
  me: "bg-chat-bubble-mine text-chat-bubble-mine-ink",
  them: "border border-border-subtle bg-chat-bubble-theirs text-ink",
};
// Where the message sits: the default variant places the bubble itself; the
// others place a wrapper that also holds the sender line.
const place = {
  me: "max-w-[88%] self-end",
  them: "max-w-[92%] self-start",
};

export function ChatBubble({
  from,
  children,
  sender,
  variant = "default",
  time,
  ticks,
  thinking = false,
  footer,
  error,
  onClick,
  disabled,
  menu,
}: ChatBubbleProps) {
  const mine = from === "me";
  const body = cn("body flex flex-col items-start gap-1 rounded-sm px-3.5 py-2.5 text-left", colors[from]);
  const hasMeta = Boolean(time) || Boolean(ticks);
  const content = (
    <>
      {thinking ? <TypingIndicator /> : children}
      {!thinking && error && <span className="caption font-medium text-warning-ink">{error}</span>}
      {!thinking && footer}
      {hasMeta && !thinking && (
        <span className="meta flex items-center gap-1 self-end">
          {time && <span className={mine ? "text-chat-bubble-mine-meta" : "text-text-muted"}>{time}</span>}
          {variant === "expert-ai" && (
            <SparkleIcon
              size={12}
              className="shrink-0 text-text-muted"
              role="img"
              aria-label="Answered with AI assistance"
            />
          )}
          {mine && ticks && <Ticks status={ticks} />}
        </span>
      )}
    </>
  );

  if (mine && variant === "default") {
    return onClick ? (
      <button
        type="button"
        onClick={onClick}
        disabled={disabled}
        className={cn(body, place.me, "disabled:cursor-default")}
      >
        {content}
      </button>
    ) : (
      <div className={cn(body, place.me)}>{content}</div>
    );
  }

  const legacy = variant === "default";
  return (
    <div className={cn("flex flex-col gap-1.5 animate-[wiPop_0.35s_ease-out]", legacy ? "self-stretch" : cn(place[from], mine ? "items-end" : "items-start"))}>
      {legacy && sender && (
        <div className="caption m-0 flex items-center gap-1.5 font-semibold text-text-secondary">
          <Avatar name={sender.name} size="sm" />
          {sender.label ?? sender.name}
          {sender.ai && <span className="tag rounded-pill bg-ai-tint px-1.5 py-px text-ai-ink">AI</span>}
        </div>
      )}
      {variant === "wi" && (
        <p className={cn("caption m-0 flex items-center gap-1.5 self-stretch", mine && "justify-end")}>
          <Logo size={16} alt="" />
          <span className="font-semibold text-text-secondary">Wi</span>
        </p>
      )}
      {!legacy && variant !== "wi" && sender && (
        <div className={cn("caption m-0 flex items-center gap-1.5 self-stretch", mine && "justify-end")}>
          <span className="min-w-0 truncate font-semibold text-text-secondary">{sender.name}</span>
          {variant === "twin" && <span className="tag shrink-0 rounded-pill bg-ai-tint px-1.5 py-px text-ai-ink">AI twin</span>}
          {menu && <span className="ml-auto shrink-0">{menu}</span>}
        </div>
      )}
      <div className={cn(body, legacy && place[from], !legacy && "self-stretch")}>{content}</div>
    </div>
  );
}
