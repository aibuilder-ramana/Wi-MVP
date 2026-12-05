// design-system/components/ChatBubble/README.md
// Chat messages. Mine: brand-blue, on the right. Theirs (the AI twin): white
// with a border, on the left, with the sender OUTSIDE the bubble, above it on
// the left — small avatar, name and an "AI" tag (AI is always labelled).
import type { ReactNode } from "react";
import { Avatar } from "./Avatar";
import { cn } from "./cn";

type ChatBubbleProps = {
  from: "me" | "them";
  children: ReactNode;
  /** Theirs only: who is talking, shown above the bubble. */
  sender?: { name: string; label: string; ai?: boolean };
  /** Mine only: makes the bubble a button (a question to tap). */
  onClick?: () => void;
  disabled?: boolean;
};

const shape = {
  me: "max-w-[88%] self-end rounded-sm bg-brand-blue text-white",
  them: "max-w-[92%] self-start rounded-sm border border-border-subtle bg-surface-card text-ink",
};

export function ChatBubble({ from, children, sender, onClick, disabled }: ChatBubbleProps) {
  const body = cn("flex flex-col items-start gap-1 px-3.5 py-2.5 text-left", shape[from]);

  if (from === "me") {
    return onClick ? (
      <button type="button" onClick={onClick} disabled={disabled} className={cn(body, "disabled:cursor-default")}>
        {children}
      </button>
    ) : (
      <div className={body}>{children}</div>
    );
  }

  return (
    <div className="flex flex-col gap-1.5 self-stretch animate-[wiPop_0.35s_ease-out]">
      {sender && (
        <p className="caption m-0 flex items-center gap-1.5 font-semibold text-text-secondary">
          <Avatar name={sender.name} size="sm" />
          {sender.label}
          {sender.ai && <span className="tag rounded-pill bg-ai-tint px-1.5 py-px text-ai-ink">AI</span>}
        </p>
      )}
      <div className={body}>{children}</div>
    </div>
  );
}
